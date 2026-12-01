"""
approval.py — Human approval queue management.

Money-committing orders sit here until an owner approves, rejects, or edits.
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional

from sqlmodel import Session, select
from app.models import Order, OrderItem, ApprovalState, OrderStatus
from app.services import stock as stock_svc

logger = logging.getLogger("approval")


def get_pending_approvals(session: Session) -> List[dict]:
    """All orders currently awaiting approval."""
    stmt = select(Order).where(Order.approval_state == ApprovalState.pending)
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


def approve(session: Session, order_id: str, approved_by: str = "owner") -> dict:
    order = session.get(Order, order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")

    order.approval_state = ApprovalState.approved
    order.approved_by = approved_by
    order.approved_at = datetime.now(timezone.utc)
    order.status = OrderStatus.approved
    order.updated_at = datetime.now(timezone.utc)
    session.add(order)

    # Reserve stock for filled items
    items = session.exec(
        select(OrderItem).where(OrderItem.order_id == order_id)
    ).all()
    for item in items:
        if item.sku and item.qty_filled > 0:
            stock_svc.reserve(session, item.sku, item.qty_filled, order_id)

    session.commit()
    return {"order_id": order_id, "new_status": "approved"}


def reject(
    session: Session,
    order_id: str,
    rejected_by: str = "owner",
    reason: Optional[str] = None,
) -> dict:
    order = session.get(Order, order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")

    order.approval_state = ApprovalState.rejected
    order.status = OrderStatus.rejected
    order.cancelled_reason = reason or "owner_rejected"
    order.cancelled_at = datetime.now(timezone.utc)
    order.cancelled_by = rejected_by
    order.updated_at = datetime.now(timezone.utc)
    session.add(order)

    # Release any reservations
    items = session.exec(
        select(OrderItem).where(OrderItem.order_id == order_id)
    ).all()
    for item in items:
        if item.sku and item.qty_filled > 0:
            stock_svc.release(session, item.sku, item.qty_filled, order_id)

    session.commit()
    return {"order_id": order_id, "new_status": "rejected"}


def mark_completed(session: Session, order_id: str) -> dict:
    order = session.get(Order, order_id)
    if not order:
        raise ValueError(f"Order {order_id} not found")
    order.status = OrderStatus.completed
    order.updated_at = datetime.now(timezone.utc)
    session.add(order)

    # Deduct stock — delivery confirmed
    items = session.exec(
        select(OrderItem).where(OrderItem.order_id == order_id)
    ).all()
    for item in items:
        if item.sku and item.qty_filled > 0:
            stock_svc.sell(session, item.sku, item.qty_filled, order_id)

    session.commit()
    return {"order_id": order_id, "new_status": "completed"}

