"""Typed business tools. Money is always an integer number of paise."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .db import JOINED, TODAY


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class Lookup(Strict):
    order_id: str = Field(pattern=r"^ORD-\d{4}$")


class Order(Strict):
    id: str
    product: str
    paid: int
    name: str
    region: str
    tier: Literal["Standard", "Premium", "Enterprise"]
    state: Literal["Delivered", "In transit", "Packed", "Cancelled"]
    delivered: str | None
    defect: int
    hold: int
    quarantined: int
    ref: str | None
    amount: int | None
    settled: str | None


class Quote(Strict):
    order_id: str
    reason: Literal["existing", "hold", "transit", "expired", "cancel", "return"]
    eligible: bool
    paid: int
    fee: int
    refund: int
    days: int | None
    sources: list[str]


class Approval(Strict):
    key: str = Field(min_length=24, max_length=80)
    quote: Quote
    chaos: bool


class Receipt(Strict):
    ref: str
    amount: int
    order_id: str


def lookup_order(con, sid: str, query: Lookup) -> Order | None:
    row = con.execute(JOINED + " AND o.id=?", (sid, query.order_id)).fetchone()
    return Order(**dict(row)) if row else None


EFFECTIVE = date(2026, 12, 1)


def fee_free_days(tier: str, delivered: date) -> int:
    if tier == "Enterprise":
        return 30
    if tier == "Premium" and delivered >= EFFECTIVE:
        return 21
    return 14


def check_eligibility(order: Order, today: date = TODAY) -> Quote:
    delivered = date.fromisoformat(order.delivered) if order.delivered else None
    days = (today - delivered).days if delivered else None

    def result(reason, sources, eligible=False, fee=0):
        return Quote(
            order_id=order.id,
            reason=reason,
            eligible=eligible,
            paid=order.paid,
            days=days,
            fee=fee,
            refund=order.paid - fee if eligible else 0,
            sources=sources,
        )

    if order.ref:
        return result("existing", ["refunds.3"])
    if order.hold:
        return result("hold", ["fraud.1"])
    if order.state == "Packed":
        return result("cancel", ["cancellation.1"], True)
    if days is None or days < 0 or order.state != "Delivered":
        return result("transit", ["cancellation.1"])
    if order.defect:
        return result("return" if days <= 45 else "expired", ["defects.1"], days <= 45)
    if days > 30:
        return result("expired", ["refunds.1"])
    sources = ["refunds.1"]
    if order.tier == "Enterprise":
        return result("return", sources + ["tiers.1"], True)
    free_days = fee_free_days(order.tier, delivered)
    if order.tier == "Premium":
        if delivered >= EFFECTIVE:
            sources.append("addendum.1")
        else:
            sources.append("tiers.2")
    fee = (order.paid + 5) // 10 if days > free_days else 0
    return result("return", sources + ["refunds.2"], True, fee)


def execute_refund(con, sid: str, approval: Approval) -> Receipt:
    """Called inside the approval transaction, never exposed as a model action."""
    q = approval.quote
    if not q.eligible or q.refund <= 0 or q.paid != q.fee + q.refund:
        raise ValueError("Invalid quote")
    ref = "RF-" + approval.key[:10]
    con.execute(
        "INSERT INTO refunds VALUES(?,?,?,?,?)", (sid, q.order_id, ref, q.refund, TODAY.isoformat())
    )
    return Receipt(ref=ref, amount=q.refund, order_id=q.order_id)
