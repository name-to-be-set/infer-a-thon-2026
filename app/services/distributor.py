"""
distributor.py — Supplier management, low-stock detection and restock orders.

Every step (detection, recommendation, draft, approve, send, receive, cancel)
writes an audit entry so the dashboard can show who did what and when.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlmodel import Session, select

from app.models import (
    Catalogue,
    Distributor,
    DistributorProduct,
    RestockItem,
    RestockOrder,
    RestockOrderStatus,
    StockEvent,
    StockEventType,
)
from app.services import audit as audit_svc


class DistributorService:
    """Service for managing distributors and restock orders."""

    def __init__(self, session: Session):
        self.session = session

    def _audit(self, step: str, output_summary: str,
               input_summary: Optional[str] = None, order_id: Optional[str] = None,
               success: bool = True):
        return audit_svc.log(
            self.session,
            step,
            order_id=order_id,
            input_summary=input_summary,
            output_summary=output_summary,
            success=success,
        )

    # === DISTRIBUTOR MANAGEMENT ===

    def add_distributor(self, name: str, phone: str, contact_person: str = None,
                        email: str = None, address: str = None,
                        lead_time_days: int = 2, min_order_qty: float = 10,
                        reliability_score: int = 5, is_active: bool = True):
        """Add a new distributor."""
        distributor = Distributor(
            name=name,
            phone=phone,
            contact_person=contact_person,
            email=email,
            address=address,
            lead_time_days=lead_time_days,
            min_order_qty=min_order_qty,
            reliability_score=reliability_score,
            is_active=is_active,
        )
        self.session.add(distributor)
        self.session.commit()
        self._audit(
            "distributor_added",
            f"distributor {distributor.id}: {name}, reliability={reliability_score}, "
            f"lead={lead_time_days} days",
            input_summary=f"name={name} phone={phone}",
        )
        return distributor

    def get_all_distributors(self, active_only: bool = True):
        """Get list of all distributors."""
        query = select(Distributor)
        if active_only:
            query = query.where(Distributor.is_active == True)  # noqa: E712
        return self.session.exec(query).all()

    def get_distributor(self, distributor_id: int):
        """Get specific distributor by ID."""
        return self.session.get(Distributor, distributor_id)

    def update_distributor(self, distributor_id: int, **kwargs):
        """Update distributor details."""
        distributor = self.session.get(Distributor, distributor_id)
        if not distributor:
            raise ValueError(f"Distributor {distributor_id} not found")
        for key, value in kwargs.items():
            if hasattr(distributor, key) and key not in ("id", "created_at"):
                setattr(distributor, key, value)
        distributor.updated_at = datetime.now(timezone.utc)
        self.session.add(distributor)
        self.session.commit()
        self._audit("distributor_updated", f"distributor {distributor_id} updated: {kwargs}")
        return distributor

    def deactivate_distributor(self, distributor_id: int):
        """Mark distributor as inactive."""
        return self.update_distributor(distributor_id, is_active=False)

    # === PRODUCT-DISTRIBUTOR MAPPING ===

    def add_supplier_product(self, distributor_id: int, sku: str,
                             supplier_price: float, min_order_qty: float = None,
                             lead_time_days: int = None):
        """Map a product to a distributor with its supply price."""
        distributor = self.session.get(Distributor, distributor_id)
        if not distributor:
            raise ValueError(f"Distributor {distributor_id} not found")
        product = self.session.get(Catalogue, sku)
        if not product:
            raise ValueError(f"Product {sku} not found in catalogue")

        supplier_prod = self.session.exec(
            select(DistributorProduct).where(
                (DistributorProduct.distributor_id == distributor_id)
                & (DistributorProduct.sku == sku)
            )
        ).first()
        if supplier_prod:
            supplier_prod.supplier_price = supplier_price
            if min_order_qty:
                supplier_prod.min_order_qty = min_order_qty
            if lead_time_days:
                supplier_prod.lead_time_days = lead_time_days
        else:
            supplier_prod = DistributorProduct(
                distributor_id=distributor_id,
                sku=sku,
                supplier_price=supplier_price,
                min_order_qty=min_order_qty,
                lead_time_days=lead_time_days,
            )
        self.session.add(supplier_prod)
        self.session.commit()
        self._audit(
            "supplier_product_mapped",
            f"{sku} -> {distributor.name} at Rs {supplier_price:g}",
            input_summary=f"distributor={distributor_id} sku={sku}",
        )
        return supplier_prod

    def get_suppliers_for_product(self, sku: str):
        """Get all distributors who supply this product."""
        return self.session.exec(
            select(DistributorProduct).where(DistributorProduct.sku == sku)
        ).all()

    def get_supplier_price(self, distributor_id: int, sku: str) -> float:
        """Get supplier price for a product."""
        supplier_prod = self.session.exec(
            select(DistributorProduct).where(
                (DistributorProduct.distributor_id == distributor_id)
                & (DistributorProduct.sku == sku)
            )
        ).first()
        if not supplier_prod:
            raise ValueError(f"Distributor {distributor_id} doesn't supply {sku}")
        return supplier_prod.supplier_price

    # === LOW STOCK DETECTION ===

    def check_low_stock_items(self):
        """Find all items below their threshold and log the alerts."""
        low_stock_items = []
        for product in self.session.exec(select(Catalogue)).all():
            if product.stock < product.low_stock_threshold:
                low_stock_items.append({
                    "sku": product.sku,
                    "name": product.name,
                    "current_stock": product.stock,
                    "threshold": product.low_stock_threshold,
                    "shortage": product.low_stock_threshold - product.stock,
                    "unit": product.unit,
                    "price": product.price,
                })

        self._audit(
            "low_stock_check",
            f"{len(low_stock_items)} low-stock SKU(s): "
            + ", ".join(f"{x['sku']}({x['current_stock']}/{x['threshold']})"
                        for x in low_stock_items),
        )
        return low_stock_items

    # === DISTRIBUTOR RECOMMENDATION ===

    def suggest_best_distributor(self, sku: str):
        """Rank active suppliers by reliability (high) then lead time (short).

        Returns the Distributor, not the mapping row, so the API can show its
        name, lead time and reliability score.
        """
        candidates = []
        for supplier in self.get_suppliers_for_product(sku):
            distributor = self.session.get(Distributor, supplier.distributor_id)
            if not distributor or not distributor.is_active:
                continue
            lead = supplier.lead_time_days or distributor.lead_time_days or 0
            score = distributor.reliability_score * 10 - lead
            candidates.append((score, distributor, lead))

        if not candidates:
            self._audit(
                "distributor_recommended",
                f"no active supplier for {sku}",
                input_summary=f"sku={sku}",
                success=False,
            )
            return None

        score, best, lead = max(candidates, key=lambda entry: entry[0])
        self._audit(
            "distributor_recommended",
            f"{sku} -> {best.name} (reliability={best.reliability_score}, "
            f"lead={lead} days, score={score:g})",
            input_summary=f"sku={sku}",
        )
        return best

    # === RESTOCK ORDER CREATION ===

    def create_draft_restock_order(self, distributor_id: int, items: list,
                                   user_id: str = "system", notes: str = None):
        """Draft a supplier order: [{sku, qty}, ...]."""
        distributor = self.session.get(Distributor, distributor_id)
        if not distributor:
            raise ValueError(f"Distributor {distributor_id} not found")

        total_cost = 0.0
        total_items = 0
        for item in items:
            sku, qty = item["sku"], item["qty"]
            supplier_prod = self.session.exec(
                select(DistributorProduct).where(
                    (DistributorProduct.distributor_id == distributor_id)
                    & (DistributorProduct.sku == sku)
                )
            ).first()
            if not supplier_prod:
                raise ValueError(f"Distributor doesn't supply {sku}")
            total_cost += supplier_prod.supplier_price * qty
            total_items += qty

        lead_time = distributor.lead_time_days or 2
        order = RestockOrder(
            distributor_id=distributor_id,
            created_by_user_id=user_id,
            status=RestockOrderStatus.draft,
            total_items_ordered=total_items,
            total_cost=round(total_cost, 2),
            expected_delivery_date=datetime.now(timezone.utc) + timedelta(days=lead_time),
            notes=notes,
        )
        self.session.add(order)
        self.session.flush()

        for item in items:
            sku, qty = item["sku"], item["qty"]
            supplier_prod = self.session.exec(
                select(DistributorProduct).where(
                    (DistributorProduct.distributor_id == distributor_id)
                    & (DistributorProduct.sku == sku)
                )
            ).first()
            self.session.add(RestockItem(
                restock_order_id=order.id,
                sku=sku,
                qty_ordered=qty,
                unit_price=supplier_prod.supplier_price,
                line_total=supplier_prod.supplier_price * qty,
            ))

        self.session.commit()
        self._audit(
            "restock_draft",
            f"draft #{order.id} for {distributor.name}: {total_items:g} units, "
            f"Rs {order.total_cost:g}",
            input_summary=f"distributor={distributor_id} items={items}",
            order_id=str(order.id),
        )
        return order

    # === RESTOCK ORDER MANAGEMENT ===

    def get_pending_restock_orders(self):
        """All draft/approved/sent orders."""
        return self.session.exec(
            select(RestockOrder).where(
                RestockOrder.status.in_([
                    RestockOrderStatus.draft,
                    RestockOrderStatus.approved,
                    RestockOrderStatus.sent,
                ])
            )
        ).all()

    def get_restock_order(self, order_id: int):
        return self.session.get(RestockOrder, order_id)

    def get_restock_items(self, order_id: int):
        return self.session.exec(
            select(RestockItem).where(RestockItem.restock_order_id == order_id)
        ).all()

    def approve_restock_order(self, order_id: int, user_id: str = None):
        """draft -> approved."""
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        if order.status != RestockOrderStatus.draft:
            raise ValueError(f"Can only approve draft orders, got {order.status}")
        order.status = RestockOrderStatus.approved
        order.approved_at = datetime.now(timezone.utc)
        self.session.add(order)
        self.session.commit()
        self._audit(
            "restock_approved",
            f"restock #{order_id} approved by {user_id or 'owner'}",
            order_id=str(order_id),
        )
        return order

    def send_restock_order(self, order_id: int):
        """approved -> sent."""
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        if order.status != RestockOrderStatus.approved:
            raise ValueError(f"Can only send approved orders, got {order.status}")
        order.status = RestockOrderStatus.sent
        order.sent_at = datetime.now(timezone.utc)
        self.session.add(order)
        self.session.commit()
        self._audit(
            "restock_sent",
            f"restock #{order_id} sent to distributor {order.distributor_id}",
            order_id=str(order_id),
        )
        return order

    def receive_restock_order(self, order_id: int, received_items: dict = None):
        """sent -> received: auto-update stock and write immutable StockEvents."""
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        if order.status != RestockOrderStatus.sent:
            raise ValueError(f"Can only receive sent orders, got {order.status}")

        distributor = self.session.get(Distributor, order.distributor_id)
        received_lines = []
        for line_item in self.get_restock_items(order_id):
            qty_received = (
                received_items[line_item.sku]
                if received_items and line_item.sku in received_items
                else line_item.qty_ordered
            )
            if not self.session.get(Catalogue, line_item.sku):
                raise ValueError(f"Product {line_item.sku} not found in catalogue")
            qty = int(round(float(qty_received)))
            product = self.session.get(Catalogue, line_item.sku)
            product.stock += qty
            product.stock_qty = product.stock
            product.updated_at = datetime.now(timezone.utc)
            self.session.add(product)
            self.session.add(StockEvent(
                sku=line_item.sku,
                event_type=StockEventType.restock,
                quantity_change=qty,
                quantity_after=product.stock,
                order_id=str(order_id),
                supplier=distributor.name if distributor else None,
                notes=f"Received against restock order #{order_id}",
                created_by=f"restock-order-{order_id}",
            ))
            line_item.qty_received = qty_received
            self.session.add(line_item)
            received_lines.append(f"{line_item.sku} +{qty_received:g}")

        order.status = RestockOrderStatus.received
        order.received_at = datetime.now(timezone.utc)
        order.actual_delivery_date = order.received_at
        self.session.add(order)
        self.session.commit()
        self._audit(
            "restock_received",
            f"restock #{order_id} received: " + ", ".join(received_lines)
            + "; stock updated and StockEvents written",
            order_id=str(order_id),
        )
        return order

    def cancel_restock_order(self, order_id: int):
        """Cancel at any point before receipt."""
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        if order.status == RestockOrderStatus.received:
            raise ValueError("Cannot cancel received orders")
        previous = order.status.value if hasattr(order.status, "value") else order.status
        order.status = RestockOrderStatus.cancelled
        self.session.add(order)
        self.session.commit()
        self._audit(
            "restock_cancelled",
            f"restock #{order_id} cancelled from {previous}",
            order_id=str(order_id),
        )
        return order
