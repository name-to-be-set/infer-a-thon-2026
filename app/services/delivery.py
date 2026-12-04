"""
delivery.py — Delivery partner mock with status timeline.

Tracks delivery from request through pickup to delivery.
All partner assignments and status changes are audited.
"""

from datetime import datetime, timezone
from typing import Optional, List

from sqlmodel import Session, select

from app.models import (
    Delivery, Order, OrderStatus, AuditEntry,
)
from app.services import audit as audit_svc


class DeliveryService:
    """Manage delivery partners and status timeline."""

    STATUS_ORDER = ["requested", "picked_up", "delivered"]

    def __init__(self, session: Session):
        self.session = session

    def _audit(self, step: str, output_summary: str,
               order_id: Optional[str] = None, success: bool = True):
        return audit_svc.log(
            self.session,
            step,
            order_id=order_id,
            input_summary=None,
            output_summary=output_summary,
            success=success,
        )

    def assign_partner(self, order_id: str, partner: str) -> Delivery:
        """Assign a delivery partner to an order (status: requested)."""
        order = self.session.get(Order, order_id)
        if not order:
            raise ValueError(f"Order {order_id} not found")

        # Check if delivery already exists
        existing = self.session.exec(
            select(Delivery).where(Delivery.order_id == order_id)
        ).first()
        if existing:
            existing.partner = partner
            existing.status = "requested"
            existing.requested_at = datetime.now(timezone.utc)
            self.session.add(existing)
            self.session.commit()
            self._audit(
                "delivery_assigned",
                f"Delivery partner '{partner}' assigned to order {order_id} "
                f"(status: requested)",
                order_id=order_id,
            )
            return existing

        delivery = Delivery(
            order_id=order_id,
            partner=partner,
            status="requested",
            requested_at=datetime.now(timezone.utc),
        )
        self.session.add(delivery)
        self.session.commit()
        self._audit(
            "delivery_assigned",
            f"Delivery partner '{partner}' assigned to order {order_id} "
            f"(status: requested)",
            order_id=order_id,
        )
        return delivery

    def update_status(self, order_id: str, status: str) -> Delivery:
        """Update delivery status: requested -> picked_up -> delivered."""
        delivery = self.session.exec(
            select(Delivery).where(Delivery.order_id == order_id)
        ).first()
        if not delivery:
            raise ValueError(f"No delivery found for order {order_id}")

        if status not in self.STATUS_ORDER:
            raise ValueError(
                f"Invalid status '{status}'. Must be one of: {', '.join(self.STATUS_ORDER)}"
            )

        current_index = self.STATUS_ORDER.index(delivery.status)
        new_index = self.STATUS_ORDER.index(status)
        if new_index <= current_index:
            raise ValueError(
                f"Cannot move from '{delivery.status}' to '{status}'. "
                f"Status must progress: {', '.join(self.STATUS_ORDER)}"
            )

        delivery.status = status
        if status == "delivered":
            delivery.delivered_at = datetime.now(timezone.utc)
        self.session.add(delivery)
        self.session.commit()

        # If delivered, mark order as completed
        if status == "delivered":
            order = self.session.get(Order, order_id)
            if order:
                order.status = OrderStatus.completed
                order.updated_at = datetime.now(timezone.utc)
                self.session.add(order)
                self.session.commit()

        self._audit(
            "delivery_status_updated",
            f"Order {order_id} delivery status: {delivery.status} -> {status} "
            f"(partner: {delivery.partner})",
            order_id=order_id,
        )
        return delivery

    def get_delivery(self, order_id: str) -> Optional[Delivery]:
        """Get delivery record for an order."""
        return self.session.exec(
            select(Delivery).where(Delivery.order_id == order_id)
        ).first()

    def get_all_deliveries(self) -> List[Delivery]:
        """Get all deliveries ordered by most recent."""
        return self.session.exec(
            select(Delivery).order_by(Delivery.requested_at.desc())
        ).all()
