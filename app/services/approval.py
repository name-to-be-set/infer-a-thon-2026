"""
approval.py — Human approval queue and the delivery gate.

NEVER create a delivery request before the payment/khata rule passes:
  (a) payment_now is verified, AND
  (b) remainder is zero, OR the shopkeeper approved the khata remainder and
      customer.khata_balance + remainder <= customer.credit_limit.
"""

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

from sqlmodel import Session, select

from app.database import get_session_id
from app.config import settings
from app.models import (
    ApprovalState,
    Customer,
    Delivery,
    Order,
    OrderItem,
    OrderStatus,
    OutboundMessage,
    Payment,
    PaymentStatus,
)
from app.services import audit as audit_svc
from app.services import stock as stock_svc

logger = logging.getLogger("approval")


def get_pending_approvals(session: Session) -> List[dict]:
    """All orders currently awaiting approval."""
    stmt = select(Order).where(
        Order.approval_state == ApprovalState.pending,
        Order.session_id == get_session_id(session),
    )
    orders = session.exec(stmt).all()
    result = []
    for order in orders:
        items = session.exec(
            select(OrderItem).where(OrderItem.order_id == order.id)
        ).all()
        result.append({
            "order_id": order.id,
            "buyer": order.buyer_raw or order.customer_id,
            "decision": order.decision,
            "reasons": order.get_reasons(),
            "total_value": order.total_value,
            "items": [
                {
                    "name": i.name,
                    "sku": i.sku,
                    "qty_requested": i.qty_requested,
                    "qty_filled": i.qty_filled,
                    "match_score": i.match_score,
                }
                for i in items
            ],
            "created_at": order.created_at.isoformat(),
            "status": order.status,
        })
    return result


def can_send_to_delivery(session: Session, order: Order) -> Dict:
    """Pure backend check — no writes, no side effects."""
    expected = float(order.total_value or 0)
    payments = session.exec(
        select(Payment).where(Payment.order_id == order.id)
    ).all()
    verified = sum(
        float(p.amount) for p in payments if p.status == PaymentStatus.verified
    )
    remainder = round(max(0.0, expected - verified), 2)
    customer = (
        session.get(Customer, order.customer_id) if order.customer_id else None
    )

    payment_verified = verified > 0
    khata_ok = remainder <= 0
    if remainder > 0 and order.khata_approved_by and customer:
        khata_ok = (
            float(customer.khata_balance) + remainder
            <= float(customer.credit_limit)
        )

    if not payment_verified:
        reason = "No verified payment received — cannot send to delivery."
    elif not khata_ok and not order.khata_approved_by:
        reason = (
            f"Remainder Rs {remainder:g} needs the shopkeeper's 'approve khata' decision."
        )
    elif not khata_ok:
        reason = (
            f"Khata Rs {float(customer.khata_balance):g} + remainder Rs {remainder:g} "
            f"exceeds the credit limit Rs {float(customer.credit_limit):g}."
        )
    else:
        reason = (
            f"Payment Rs {verified:g} verified; "
            f"{'remainder covered by approved khata' if remainder > 0 else 'fully paid'}."
        )

    return {
        "allowed": payment_verified and khata_ok,
        "verified": verified,
        "remainder": remainder,
        "khata_approved_by": order.khata_approved_by,
        "reason": reason,
    }


def _block(session: Session, order: Order, approved_by: str, check: Dict) -> None:
    """Keep the order waiting for payment and alert the shopkeeper."""
    order.status = OrderStatus.awaiting_payment
    order.needs_approval = True
    order.approval_state = ApprovalState.pending
    order.updated_at = datetime.now(timezone.utc)
    session.add(order)
    session.commit()
    audit_svc.log(
        session,
        "approval_blocked",
        actor=approved_by,
        order_id=order.id,
        input_summary=f"action=approve by {approved_by}",
        output_summary=check["reason"],
        success=False,
        error_message=check["reason"],
    )


def approve(session: Session, order_id: str, approved_by: str = "owner") -> dict:
    """Approve an order: deduct stock, release the reply, create a delivery request."""
    order = session.get(Order, order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")

    check = can_send_to_delivery(session, order)
    if not check["allowed"]:
        _block(session, order, approved_by, check)
        raise ValueError(check["reason"])

    now = datetime.now(timezone.utc)
    order.approval_state = ApprovalState.approved
    order.approved_by = approved_by
    order.approved_at = now
    order.status = OrderStatus.approved
    order.updated_at = now
    session.add(order)

    # Deduct stock now (not just reserve) and write immutable stock events.
    items = session.exec(
        select(OrderItem).where(OrderItem.order_id == order_id)
    ).all()
    for item in items:
        if item.sku and item.qty_filled > 0:
            stock_svc.sell(session, item.sku, item.qty_filled, order_id)

    # Release the already guard-checked reply that was held for approval.
    for message in session.exec(
        select(OutboundMessage).where(OutboundMessage.order_id == order_id)
    ).all():
        if message.sent_at is None:
            message.sent_at = now
            session.add(message)

    # Never reached before the gate passes.
    delivery = Delivery(
        order_id=order_id,
        partner=settings.DELIVERY_PARTNER,
        status="requested",
        requested_at=now,
    )
    session.add(delivery)
    session.commit()

    audit_svc.log(
        session,
        "approval",
        actor=approved_by,
        order_id=order_id,
        input_summary=f"action=approve by {approved_by}; {check['reason']}",
        output_summary=(
            f"approved at {now.isoformat()}; stock deducted; reply released; "
            f"delivery requested with {settings.DELIVERY_PARTNER}"
        ),
    )
    return {
        "order_id": order_id,
        "new_status": "approved",
        "delivery_id": delivery.id,
        "delivery_partner": settings.DELIVERY_PARTNER,
    }


def reject(
    session: Session,
    order_id: str,
    rejected_by: str = "owner",
    reason: Optional[str] = None,
) -> dict:
    """Cancel the order. Nothing is deducted and no delivery is created."""
    order = session.get(Order, order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")

    now = datetime.now(timezone.utc)
    order.approval_state = ApprovalState.rejected
    order.status = OrderStatus.rejected
    order.cancelled_reason = reason or "owner_rejected"
    order.cancelled_at = now
    order.cancelled_by = rejected_by
    order.updated_at = now
    session.add(order)
    session.commit()

    audit_svc.log(
        session,
        "approval",
        actor=rejected_by,
        order_id=order_id,
        input_summary=f"action=reject by {rejected_by}; reason={reason or 'owner_rejected'}",
        output_summary=f"rejected at {now.isoformat()}; nothing deducted",
    )
    return {"order_id": order_id, "new_status": "rejected"}


def mark_completed(
    session: Session, order_id: str, completed_by: str = "owner"
) -> dict:
    """Mark a delivered order complete. Stock was already deducted on approve."""
    order = session.get(Order, order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")

    now = datetime.now(timezone.utc)
    order.status = OrderStatus.completed
    order.updated_at = now
    session.add(order)
    session.commit()

    audit_svc.log(
        session,
        "approval",
        actor=completed_by,
        order_id=order_id,
        input_summary=f"action=complete by {completed_by}",
        output_summary=f"marked delivered at {now.isoformat()}",
    )
    return {"order_id": order_id, "new_status": "completed"}
