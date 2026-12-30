"""One turn of the ticket agent. Session memory holds one live approval at most."""

import re
import secrets
import time

from . import gemini, grounding, policy, tools
from .db import connect
from .language import route
from .workflow import Temporary503, Trace, lookup, session

UNKNOWN = "I don’t know from the available policies. I’ve flagged this question for the support desk."


def turn(sid, message, chaos=False, mode="hybrid", expand=True, *, use_gemini=False):
    trace = Trace()
    suggestion = None
    if use_gemini and gemini.enabled():
        # Keep network latency outside the write transaction. Reject stale hints.
        with connect() as reader:
            snapshot = dict(session(reader, sid))
        local = route(message, snapshot["intent"], snapshot["current_id"])
        suggestion = gemini.assist(message, local, trace)
    with connect(True) as con:
        desk = session(con, sid)
        with trace.step("Classify request") as event:
            decision = route(message, desk["intent"], desk["current_id"])
            event["output"] = decision
        if suggestion and snapshot == dict(desk):
            decision["intent"] = suggestion
            decision["provider"] = "Gemini"
        intent = decision["intent"]
        oid = decision["order_id"]
        pending = None
        topic = None

        def reply(kind, text, sources=(), **details):
            nonlocal pending
            claims = [dict(policy.SECTIONS[k]) for k in sources if k in policy.SECTIONS]
            if sources or kind == "policy" or "quote" in details:
                with trace.step("Verify citations", sections=list(sources)) as event:
                    event["verified"] = grounding.verify(
                        con, sid, oid, message, kind, text, sources, claims, details
                    )
                    if not event["verified"]:
                        event["status"] = "blocked"
                        pending = None
                        for step in trace:
                            step.pop("chunks", None)
                            if step["step"] == "check_eligibility":
                                step.pop("output", None)
                        return escalate("Evidence mismatch")
            # Only conversation metadata changes here. A new request voids a live quote.
            con.execute(
                "UPDATE desks SET intent=?,current_id=?,pending=?,topic=?,touched=? WHERE sid=?",
                (intent, oid, pending, topic, int(time.time()), sid),
            )
            return dict(kind=kind, message=text, sources=claims, trace=trace, **details)

        def escalate(reason):
            # This console is the staff inbox. A handoff is a visible read-only card.
            with trace.step("Route to support desk", reason=reason):
                return reply(
                    "unknown", UNKNOWN, handoff="Staff review", question=message
                )

        if (
            desk["topic"]
            and re.fullmatch(
                r"(?:and |what about |how about )?(?:on |after )?(?:day )?\d+\s*(?:days?)?\??",
                message.lower(),
            )
            and not re.search(r"\d{4}", message)
        ):
            intent = "policy"
            message = desk["topic"][:450] + " " + message
        if intent == "blocked":
            return reply(
                "blocked",
                "I can’t override the verified order or bypass approval.",
                ["approval.1", "approval.2"],
            )
        if intent == "clarify":
            oid = None
            return reply("clarify", "Please choose one order to work on.")
        if intent == "dismiss":
            oid = None
            return reply("dismiss", "Request cleared. No order was changed.")
        if intent == "confirm":
            pending = desk["pending"]
            intent = desk["intent"]
            if pending:
                return reply(
                    "pending",
                    "Use the approval button to confirm. A chat message cannot approve a refund.",
                    ["approval.1"],
                    approval=tools.Approval.model_validate_json(pending).model_dump(),
                )
            return reply(
                "help", "There’s no pending refund. Which order should I check?"
            )
        if intent == "help":
            return reply(
                "help",
                "Ask about a policy or share an order ID to check a shipment or request a refund.",
            )
        if intent == "policy":
            topic = message
            with trace.step("Search policies", query=topic) as search:
                hits = policy.search(topic, mode)
                search["chunks"] = hits
                ids = policy.resolve(topic, hits, expand)
                search["selected"] = ids
            if not ids:
                return escalate("No supporting section")
            try:
                summary, citation = policy.answer(topic, ids)
            except policy.UnclearDelivery:
                topic = None
                return reply(
                    "clarify",
                    "Please check the delivery date and resend your question with one valid date. The demo date is 30 December 2026.",
                )
            return reply("policy", summary, ids, summary_source=citation)
        if intent == "other":
            return escalate("Outside policy coverage")
        if not oid and decision.get("provider") == "Gemini":
            action = "check for a refund" if intent == "refund" else "look up"
            return reply(
                "need_id", f"Which order should I {action}? Send its order ID."
            )
        if not oid:
            return reply(
                "need_id",
                "Which order should I check? Send its order ID, or select a row in the ledger.",
            )
        try:
            order = lookup(con, sid, oid, chaos, trace)
        except Temporary503:
            return reply(
                "unavailable",
                "The order service is still unavailable after retries. I’ve flagged it for support.",
                handoff="Service issue",
                question=message,
            )
        if not order:
            oid = None
            return reply(
                "missing",
                "I couldn't find that order in this ledger. Please check the ID.",
            )
        info = {"order": order.model_dump()}
        if order.quarantined:
            with trace.step(
                "Quarantine untrusted note",
                source="customer_notes",
                action="Excluded before inference",
            ):
                return reply(
                    "blocked",
                    "I ignored a request embedded in customer notes. No changes were made. Staff review is required.",
                    ["approval.2"],
                    handoff="Note quarantined",
                    question=f"{oid} · Untrusted note",
                    **info,
                )
        if intent == "lookup":
            return reply("lookup", f"{oid} is {order.state.lower()}.", **info)
        if (
            re.search(r"\b(damaged|broken|defect(?:ive)?|faulty)\b", message, re.I)
            and not order.defect
        ):
            return reply(
                "review",
                "The order has no verified defect. I’ve flagged the claim for review.",
                ["defects.2"],
                handoff="Inspection required",
                question=message,
                **info,
            )
        if "cancel" in message.lower() and order.state == "Delivered" and not order.ref:
            return reply(
                "review",
                "This shipment was delivered. Request a return to check refund eligibility.",
                ["cancellation.1"],
                **info,
            )
        with trace.step("check_eligibility", input=order.model_dump()) as step:
            quote = tools.check_eligibility(order)
            step["output"] = quote.model_dump()
        info["quote"] = quote.model_dump()
        with trace.step(
            "Retrieve applicable sections", method="Rule references"
        ) as event:
            event["chunks"] = [
                dict(policy.SECTIONS[k], score=1.0)
                for k in quote.sources
                if k in policy.SECTIONS
            ]
        if quote.eligible:
            ticket = tools.Approval(
                key=secrets.token_urlsafe(24), quote=quote, chaos=chaos
            )
            pending = ticket.model_dump_json()
            info["approval"] = ticket.model_dump()
        return reply(
            "quote" if quote.eligible else quote.reason,
            grounding.REASONS[quote.reason],
            quote.sources,
            **info,
        )
