"""Bounded tool calls, fault injection, and recovery for a local payment ledger."""

import json
import secrets
import time
from contextlib import contextmanager

from . import grounding, tools
from .db import connect
from .tools import Approval, Lookup, Receipt

BACKOFF = (0.08, 0.16)
MAX_STEPS = 18
UNAVAILABLE = "ORD-1039"
TIMEOUT = "ORD-1040"


class StaleApproval(Exception):
    pass


class SessionExpired(Exception):
    pass


class Temporary503(Exception):
    pass


class Trace(list):
    @contextmanager
    def step(self, name, **details):
        if len(self) >= MAX_STEPS:
            raise RuntimeError("Step limit reached. Transaction rolled back.")
        event = dict(step=name, status="ok", **details)
        self.append(event)
        start = time.perf_counter()
        try:
            yield event
        except (Temporary503, TimeoutError) as exc:
            event["status"] = "503" if isinstance(exc, Temporary503) else "timeout"
            raise
        finally:
            event["ms"] = round((time.perf_counter() - start) * 1000, 3)

    def retry(self, attempt):
        delay = BACKOFF[attempt]
        with self.step("Retry backoff", delay_ms=int(delay * 1000)):
            time.sleep(delay)


def session(con, sid):
    row = con.execute("SELECT * FROM desks WHERE sid=?", (sid,)).fetchone()
    if not row:
        raise SessionExpired
    return row


def lookup(con, sid, oid, chaos, trace):
    for attempt in range(len(BACKOFF) + 1):
        try:
            with trace.step("lookup_order", input={"order_id": oid}, attempt=attempt + 1) as log:
                if chaos and oid == UNAVAILABLE and attempt == 0:
                    raise Temporary503
                order = tools.lookup_order(con, sid, Lookup(order_id=oid))
                log["output"] = order.model_dump() if order else None
                return order
        except Temporary503:
            if attempt == len(BACKOFF):
                raise
            trace.retry(attempt)


def gateway(con, sid, approval):
    if approval.chaos and approval.quote.order_id == TIMEOUT:
        raise TimeoutError("No refund acknowledgement")
    return tools.execute_refund(con, sid, approval)


def settle(con, sid, approval, trace):
    oid = approval.quote.order_id
    cancel = approval.quote.reason == "cancel"
    if cancel:
        with trace.step("Cancel shipment", order_id=oid):
            con.execute(
                "UPDATE shipments SET state='Cancelled' WHERE sid=? AND order_id=?", (sid, oid)
            )
    for attempt in range(len(BACKOFF) + 1):
        try:
            data = {
                "quote": approval.quote.model_dump(),
                "chaos": approval.chaos,
                "key": "[redacted]",
            }
            with trace.step("execute_refund", attempt=attempt + 1, input=data) as log:
                receipt = gateway(con, sid, approval)
                log["output"] = receipt.model_dump()
                return receipt
        except TimeoutError:
            # This service's SQLite ledger is authoritative even on a lost acknowledgement.
            with trace.step("Reconcile payment", order_id=oid) as check:
                saved = con.execute(
                    "SELECT order_id, amount, ref FROM refunds WHERE sid=? AND order_id=?",
                    (sid, oid),
                ).fetchone()
                check["output"] = dict(saved) if saved else "Confirmed absent"
                if saved:
                    return Receipt(**dict(saved))
            if attempt < len(BACKOFF):
                trace.retry(attempt)
    if cancel:
        with trace.step("Restore shipment", order_id=oid):
            con.execute(
                "UPDATE shipments SET state='Packed' WHERE sid=? AND order_id=?", (sid, oid)
            )
    return None


def approve(sid, key):
    # The single writer lock covers the token, the order, the ledger, and replay data.
    with connect(True) as con:
        desk = session(con, sid)
        previous = con.execute(
            "SELECT response FROM receipts WHERE sid=? AND token=?", (sid, key)
        ).fetchone()
        if previous:
            return dict(json.loads(previous[0]), replay=True)
        if not desk["pending"]:
            raise StaleApproval
        approval = Approval.model_validate_json(desk["pending"])
        if not secrets.compare_digest(approval.key, key):
            raise StaleApproval
        trace = Trace()
        q = approval.quote
        with trace.step("Revalidate approval", order_id=q.order_id) as step:
            order = tools.lookup_order(con, sid, Lookup(order_id=q.order_id))
            if not q.eligible or not grounding.quote_supported(order, q):
                raise StaleApproval
            step["output"] = q.model_dump()
        receipt = settle(con, sid, approval, trace)
        if receipt:
            result = dict(
                kind="success",
                receipt=receipt.model_dump(),
                trace=trace,
                message=f"Refund recorded for {q.order_id}.",
                cancelled=q.reason == "cancel",
            )
        else:
            ref = "REV-" + secrets.token_hex(4)
            with trace.step("Escalate to support", ref=ref):
                con.execute(
                    "INSERT INTO handoffs VALUES(?,?,?,?)", (sid, ref, "Refund timeout", q.order_id)
                )
            recovery = " Shipment restored to Packed." if q.reason == "cancel" else ""
            result = dict(
                kind="escalated",
                trace=trace,
                handoff=ref,
                message=f"Refund timed out. No payment was recorded.{recovery} Escalated for review.",
            )
        con.execute("UPDATE desks SET pending=NULL,touched=? WHERE sid=?", (int(time.time()), sid))
        con.execute("INSERT INTO receipts VALUES(?,?,?)", (sid, key, json.dumps(result)))
        return result
