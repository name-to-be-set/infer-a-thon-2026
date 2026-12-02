"""
stock.py — Complete stock management service.

Every stock change is an event: restock, reserved, released, sold, adjustment.
The current stock is always the sum of events (but we also keep it denormalised
on the Catalogue row for fast reads).

RESTOCK ALERT SYSTEM:
  When a product is restocked, we scan all PARTIAL orders that have pending
  quantities for that SKU. If the new available stock can fill a pending order,
  we flag it so the owner can approve the fill from the dashboard.
"""

import logging
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlmodel import Session, select
from app.models import (
    Catalogue, StockEvent, Order, OrderItem, StockEventType, OrderStatus,
)

logger = logging.getLogger("stock")


def get_stock_status(session: Session) -> List[dict]:
    """All catalogue items with computed available = stock - reserved."""
    reserved = _reserved_by_sku(session)
    out = []
    for prod in session.exec(select(Catalogue)).all():
        res = reserved.get(prod.sku, 0)
        available = max(0, prod.stock - res)
        if available <= 0:
            status = "critical"
        elif available <= prod.low_stock_threshold:
            status = "low"
        else:
            status = "ok"
        out.append({
            "sku": prod.sku,
            "name": prod.name,
            "unit": prod.unit,
            "price": prod.price,
            "stock": prod.stock,
            "reserved": res,
            "available": available,
            "low_stock_threshold": prod.low_stock_threshold,
            "is_active": prod.is_active,
            "status": status,
        })
    return out


def _reserved_by_sku(session: Session) -> dict:
    """Sum of qty for items in approved/partially_filled orders not yet completed."""
    reserved: dict = {}
    stmt = select(OrderItem).join(Order).where(
        Order.status.in_([
            OrderStatus.awaiting_approval,
            OrderStatus.approved,
            OrderStatus.partially_filled,
        ])
    )
    for item in session.exec(stmt).all():
        if item.sku:
            reserved[item.sku] = reserved.get(item.sku, 0) + item.qty_filled
    return reserved


def restock(
    session: Session,
    sku: str,
    quantity: int,
    supplier: Optional[str] = None,
    notes: Optional[str] = None,
    created_by: str = "owner",
) -> Tuple[dict, List[dict]]:
    """
    Add stock to a product.
    Returns (stock info, list of fillable pending orders for this SKU).
    """
    prod = session.get(Catalogue, sku)
    if not prod:
        raise ValueError(f"SKU {sku} not found")

    new_stock = prod.stock + quantity
    prod.stock = new_stock
    prod.stock_qty = new_stock
    prod.updated_at = datetime.now(timezone.utc)
    session.add(prod)

    event = StockEvent(
        sku=sku,
        event_type=StockEventType.restock,
        quantity_change=quantity,
        quantity_after=new_stock,
        supplier=supplier,
        notes=notes,
        created_by=created_by,
    )
    session.add(event)
    session.commit()

    # Fire low-stock cleared + find fillable partial orders
    fillable = find_fillable_partial_orders(session, sku)
    return get_one_stock(session, sku), fillable


def adjust(
    session: Session,
    sku: str,
    quantity_change: int,
    reason: str,
    created_by: str = "owner",
) -> dict:
    """Manual stock adjustment (damage, count correction, etc.)."""
    prod = session.get(Catalogue, sku)
    if not prod:
        raise ValueError(f"SKU {sku} not found")

    new_stock = max(0, prod.stock + quantity_change)
    prod.stock = new_stock
    prod.stock_qty = new_stock
    prod.updated_at = datetime.now(timezone.utc)
    session.add(prod)

    event = StockEvent(
        sku=sku,
        event_type=StockEventType.adjustment,
        quantity_change=quantity_change,
        quantity_after=new_stock,
        notes=reason,
        created_by=created_by,
    )
    session.add(event)
    session.commit()
    return get_one_stock(session, sku)


def reserve(session: Session, sku: str, qty: float, order_id: str):
    """Reserve stock for an approved order."""
    prod = session.get(Catalogue, sku)
    if not prod:
        return
    # We don't deduct yet; reservation is tracked via order items' qty_filled
    event = StockEvent(
        sku=sku,
        event_type=StockEventType.reserved,
        quantity_change=-int(qty),
        quantity_after=prod.stock,
        order_id=order_id,
        notes=f"Reserved for order {order_id}",
    )
    session.add(event)
    session.commit()


def sell(session: Session, sku: str, qty: float, order_id: str):
    """Actually deduct stock when delivery is confirmed."""
    prod = session.get(Catalogue, sku)
    if not prod:
        return
    prod.stock = max(0, prod.stock - int(qty))
    prod.stock_qty = prod.stock
    prod.updated_at = datetime.now(timezone.utc)
    session.add(prod)
    event = StockEvent(
        sku=sku,
        event_type=StockEventType.sold,
        quantity_change=-int(qty),
        quantity_after=prod.stock,
        order_id=order_id,
        notes=f"Sold for order {order_id}",
    )
    session.add(event)
    # Check low stock
    if prod.stock <= prod.low_stock_threshold:
        alert = StockEvent(
            sku=sku,
            event_type=StockEventType.low_stock_alert,
            quantity_change=0,
            quantity_after=prod.stock,
            notes=f"Low stock: {prod.stock} <= threshold {prod.low_stock_threshold}",
        )
        session.add(alert)
    session.commit()


def release(session: Session, sku: str, qty: float, order_id: str):
    """Release a reservation (order rejected/cancelled)."""
    event = StockEvent(
        sku=sku,
        event_type=StockEventType.released,
        quantity_change=int(qty),
        quantity_after=session.get(Catalogue, sku).stock if session.get(Catalogue, sku) else 0,
        order_id=order_id,
        notes=f"Released for cancelled order {order_id}",
    )
    session.add(event)
    session.commit()


def get_one_stock(session: Session, sku: str) -> dict:
    prod = session.get(Catalogue, sku)
    if not prod:
        raise ValueError(f"SKU {sku} not found")
    reserved = _reserved_by_sku(session).get(sku, 0)
    available = max(0, prod.stock - reserved)
    status = (
        "critical" if available <= 0
        else "low" if available <= prod.low_stock_threshold
        else "ok"
    )
    return {
        "sku": prod.sku,
        "name": prod.name,
        "price": prod.price,
        "stock": prod.stock,
        "reserved": reserved,
        "available": available,
        "low_stock_threshold": prod.low_stock_threshold,
        "status": status,
    }


def find_fillable_partial_orders(session: Session, sku: str) -> List[dict]:
    """
    After a restock: find PARTIAL/partially_filled orders that have pending
    quantities for this SKU which can now be filled.
    """
    results = []
    stmt = (
        select(OrderItem)
        .where(OrderItem.sku == sku)
        .where(OrderItem.qty_pending > 0)
    )
    for item in session.exec(stmt).all():
        order = session.get(Order, item.order_id)
        if not order or order.status not in (
            OrderStatus.partially_filled, OrderStatus.approved, OrderStatus.awaiting_approval
        ):
            continue
        prod = session.get(Catalogue, sku)
        if prod and prod.stock >= item.qty_pending:
            results.append({
                "order_id": order.id,
                "buyer": order.buyer_raw or order.customer_id,
                "sku": sku,
                "product": prod.name,
                "qty_pending": item.qty_pending,
                "current_stock": prod.stock,
                "fillable": True,
            })
    return results


def get_history(session: Session, sku: Optional[str] = None, limit: int = 100) -> List[dict]:
    """Full stock event history, optionally filtered by SKU."""
    stmt = select(StockEvent).order_by(StockEvent.created_at.desc())
    if sku:
        stmt = stmt.where(StockEvent.sku == sku)
    events = session.exec(stmt).all()
    return [
        {
            "id": e.id,
            "sku": e.sku,
            "event_type": e.event_type.value,
            "quantity_change": e.quantity_change,
            "quantity_after": e.quantity_after,
            "order_id": e.order_id,
            "supplier": e.supplier,
            "notes": e.notes,
            "created_by": e.created_by,
            "created_at": e.created_at.isoformat(),
        }
        for e in events[:limit]
    ]

