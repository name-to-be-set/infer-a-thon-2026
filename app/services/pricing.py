"""
pricing.py — Authoritative price / tax / discount / delivery calculation.

All monetary calculations are done here in pure Python. The LLM is NEVER
allowed to compute prices, taxes, or totals — it only formats them for the
customer.

Rules are only applied when they are explicitly configured and supported by
the database. Nothing is invented.
"""

from dataclasses import dataclass, field
from typing import Optional
from sqlmodel import Session, select
from app.models import Catalogue, Customer
from app.config import settings


@dataclass
class LinePrice:
    sku: str
    name: str
    unit: str
    qty_requested: float
    qty_available: float
    qty_pending: float
    unit_price: float
    line_total: float
    discount: float = 0.0
    tax: float = 0.0


@dataclass
class OrderPrice:
    """Authoritative price breakdown for an order. Computed by Python, never by LLM."""
    lines: list[LinePrice] = field(default_factory=list)
    subtotal: float = 0.0
    discount: float = 0.0
    tax: float = 0.0
    delivery_charge: float = 0.0
    grand_total: float = 0.0
    currency: str = "INR"


class PricingService:
    """Computes authoritative order pricing from catalogue + customer data."""

    def __init__(self, session: Session):
        self.session = session

    def calculate_order_price(
        self,
        customer_id: Optional[str],
        items: list[dict],  # [{sku, qty_requested, unit_price_snapshot}, ...]
    ) -> OrderPrice:
        """
        Calculate authoritative pricing for an order.

        Args:
            customer_id: Customer record (for credit/tax rules, if any)
            items: List of matched items with sku, qty_requested, unit_price_snapshot

        Returns:
            OrderPrice with line totals, subtotal, discount, tax, delivery, grand_total.
        """
        order_price = OrderPrice()

        # Load customer (optional — some rules may depend on it)
        customer = None
        if customer_id:
            customer = self.session.get(Customer, customer_id)

        # Load catalogue items for real stock + price
        skus = [i["sku"] for i in items if i.get("sku")]
        catalogue = {}
        if skus:
            for sku in skus:
                prod = self.session.get(Catalogue, sku)
                if prod:
                    catalogue[sku] = prod

        for item in items:
            sku = item.get("sku")
            qty_req = float(item.get("qty_requested", 0))

            prod = catalogue.get(sku)
            if not prod:
                # No catalogue data — cannot price this item authoritatively
                line = LinePrice(
                    sku=sku or "unknown",
                    name=item.get("name", "Unknown"),
                    unit=item.get("unit", "unit"),
                    qty_requested=qty_req,
                    qty_available=0,
                    qty_pending=qty_req,
                    unit_price=item.get("unit_price_snapshot", 0.0) or 0.0,
                    line_total=0.0,
                )
                order_price.lines.append(line)
                continue

            unit_price = float(prod.price)
            qty_available = float(prod.stock)
            qty_filled = min(qty_req, qty_available)
            qty_pending = max(0, qty_req - qty_available)

            line_total = unit_price * qty_filled  # only charge for what we can supply
            discount = 0.0
            tax = 0.0

            # ── Discount rule (only if configured) ──────────────────────────
            # Example: bulk discount if qty >= threshold. Disabled by default.
            # Enable by adding discount rules to config.py and checking here.

            # ── Tax rule (only if configured) ───────────────────────────────
            # Example: GST at 5% for certain categories. Disabled by default.
            # Enable by adding tax rules to config.py and checking here.

            line = LinePrice(
                sku=sku,
                name=prod.name,
                unit=prod.unit,
                qty_requested=qty_req,
                qty_available=qty_available,
                qty_pending=qty_pending,
                unit_price=unit_price,
                line_total=line_total,
                discount=discount,
                tax=tax,
            )
            order_price.lines.append(line)

        # ── Aggregates ─────────────────────────────────────────────────────
        order_price.subtotal = sum(l.line_total for l in order_price.lines)
        order_price.discount = sum(l.discount for l in order_price.lines)
        order_price.tax = sum(l.tax for l in order_price.lines)

        # ── Delivery charge (only if configured) ───────────────────────────
        # Example: free delivery above Rs. 500, else Rs. 40 flat. Disabled by default.
        delivery_threshold = getattr(settings, "DELIVERY_FREE_ABOVE", None)
        delivery_flat = getattr(settings, "DELIVERY_FLAT_CHARGE", 0.0)
        if delivery_threshold is not None and order_price.subtotal < delivery_threshold:
            order_price.delivery_charge = delivery_flat

        order_price.grand_total = (
            order_price.subtotal - order_price.discount + order_price.tax + order_price.delivery_charge
        )
        order_price.currency = "INR"

        return order_price