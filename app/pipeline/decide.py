"""
Step 6: DECIDE — Run all business rules and return a final decision.

IMPORTANT: This is pure Python. The LLM is NEVER called here for the decision.
           The LLM may be called after this step to explain the reason in plain language.

Possible decisions:
  ACCEPT   → all items matched, stock OK, credit OK, no overdue issues
  PARTIAL  → some items can be filled, some cannot (stock short)
  HOLD   → credit exceeded or invoice overdue 45+ days
  ASK      → missing buyer, unmatched items, duplicate items, below min order
"""

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict
from datetime import datetime, timedelta

from sqlmodel import Session, select
from app.models import Catalogue, Customer, Order, OrderItem
from app.config import settings
from app.services.pricing import PricingService

logger = logging.getLogger("decide")


@dataclass
class ItemDecision:
    sku: str
    name: str
    qty_requested: float
    qty_to_fill: float
    qty_pending: float
    unit_price: float
    reason: Optional[str] = None


@dataclass
class DecisionResult:
    status: str                               # ACCEPT | PARTIAL | HOLD | ASK
    reasons: List[str] = field(default_factory=list)
    filled: List[ItemDecision] = field(default_factory=list)
    pending: List[ItemDecision] = field(default_factory=list)
    ask_fields: List[str] = field(default_factory=list)   # fields missing → need buyer reply
    total_value: float = 0.0
    needs_approval: bool = False


def decide(
    session: Session,
    customer_id: Optional[str],
    matched_items: List[dict],       # [{sku, name, qty, unit, match_status}, ...]
    unmatched_items: List[str],      # raw texts that didn't match
    ask_items: List[str],            # raw texts needing buyer clarification
    buyer_raw: Optional[str] = None,
    missing_fields: Optional[List[str]] = None,
) -> DecisionResult:
    """
    Run all business rules in priority order.
    Returns the first (highest-priority) blocking decision plus all reasons.
    """
    reasons = []
    ask_fields = []
    filled = []
    pending = []

    for missing_field in missing_fields or []:
        ask_fields.append(missing_field)
        reasons.append(f"Missing order detail: {missing_field}.")

    # ── Rule 0: Unknown buyer ─────────────────────────────────────────────────
    if not customer_id:
        ask_fields.append("buyer")
        reasons.append(
            f"Buyer '{buyer_raw or '?'}' not found in customer list. Please confirm shop name."
        )

    # ── Rule 1: Unmatched items ───────────────────────────────────────────────
    for item_text in unmatched_items:
        reasons.append(f"Item not found in catalogue: '{item_text}'.")
        ask_fields.append(f"item:{item_text}")

    # ── Rule 2: Items needing clarification ───────────────────────────────────
    for item_text in ask_items:
        reasons.append(
            f"Item '{item_text}' matched multiple products — please confirm which one."
        )
        ask_fields.append(f"clarify:{item_text}")

    # If we don't even know who the buyer is, stop here and ask
    if not matched_items and not unmatched_items and not ask_items:
        ask_fields.append("items")
        reasons.append("No order items or quantities could be identified.")

    if not customer_id or ask_fields:
        return DecisionResult(
            status="ASK",
            reasons=reasons,
            ask_fields=ask_fields,
            needs_approval=False,
        )

    # ── Load customer ─────────────────────────────────────────────────────────
    customer = session.get(Customer, customer_id)
    if not customer:
        return DecisionResult(
            status="ASK",
            reasons=["Customer record not found. Please contact the owner."],
            needs_approval=False,
        )

    # ── Rule 3: Overdue invoice 45+ days ──────────────────────────────────────
    if customer.overdue_days >= settings.OVERDUE_DAYS_LIMIT:
        reasons.append(
            f"Invoice overdue by {customer.overdue_days} days "
            f"(Rs. {customer.overdue_amount:.0f} outstanding past due date). "
            f"Owner approval required."
        )

    # ── Rule 4: Credit limit check ────────────────────────────────────────────
    # First compute estimated order value from items we can fill
    order_price = PricingService(session).calculate_order_price(
        customer_id,
        [
            {
                "sku": item["sku"],
                "name": item.get("name", "Unknown"),
                "unit": item.get("unit", "unit"),
                "qty_requested": item["qty"],
            }
            for item in matched_items
        ],
    )
    total_value = sum(
        line.qty_requested * line.unit_price for line in order_price.lines
    )
    stock_issues = []
    stock_ok_items = []

    for item in matched_items:
        sku = item["sku"]
        qty_req = item["qty"]
        prod = session.get(Catalogue, sku)
        if not prod:
            continue
        unit_price = prod.price

        if prod.stock < qty_req:
            qty_fill = prod.stock
            qty_pend = qty_req - prod.stock
            stock_issues.append(
                ItemDecision(
                    sku=sku,
                    name=prod.name,
                    qty_requested=qty_req,
                    qty_to_fill=qty_fill,
                    qty_pending=qty_pend,
                    unit_price=unit_price,
                    reason=f"Stock = {prod.stock}, requested = {qty_req}",
                )
            )
        else:
            stock_ok_items.append(
                ItemDecision(
                    sku=sku,
                    name=prod.name,
                    qty_requested=qty_req,
                    qty_to_fill=qty_req,
                    qty_pending=0,
                    unit_price=unit_price,
                )
            )

    new_outstanding = customer.outstanding + total_value

    if new_outstanding > customer.credit_limit:
        reasons.append(
            f"Credit limit Rs. {customer.credit_limit:.0f}. "
            f"Currently owed Rs. {customer.outstanding:.0f}. "
            f"This order Rs. {total_value:.0f}. "
            f"Total Rs. {new_outstanding:.0f} exceeds limit by Rs. {(new_outstanding - customer.credit_limit):.0f}."
        )

    # If credit or overdue blocked, HOLD immediately
    if any(
        "overdue" in r.lower() or "credit limit" in r.lower()
        for r in reasons
    ):
        return DecisionResult(
            status="HOLD",
            reasons=reasons,
            total_value=total_value,
            needs_approval=True,
        )

    # ── Rule 5: Minimum order value ───────────────────────────────────────────
    # Only check if we have items to fill
    filled_value = order_price.subtotal
    if filled_value < settings.MIN_ORDER_VALUE and total_value > 0:
        reasons.append(
            f"Order value Rs. {filled_value:.0f} is below minimum "
            f"Rs. {settings.MIN_ORDER_VALUE:.0f}. Would you like to add more items?"
        )
        ask_fields.append("add_items")

    if ask_fields:
        return DecisionResult(
            status="ASK",
            reasons=reasons,
            ask_fields=ask_fields,
            total_value=total_value,
            needs_approval=False,
        )

    # ── Rule 6: Stock partial ─────────────────────────────────────────────────
    for d in stock_issues:
        reasons.append(d.reason)

    filled = stock_ok_items + [
        ItemDecision(
            sku=d.sku, name=d.name,
            qty_requested=d.qty_requested,
            qty_to_fill=d.qty_to_fill,
            qty_pending=0,
            unit_price=d.unit_price,
        )
        for d in stock_issues if d.qty_to_fill > 0
    ]
    pending = [
        ItemDecision(
            sku=d.sku, name=d.name,
            qty_requested=d.qty_requested,
            qty_to_fill=0,
            qty_pending=d.qty_pending,
            unit_price=d.unit_price,
        )
        for d in stock_issues if d.qty_pending > 0
    ]

    if stock_issues:
        for d in stock_issues:
            reasons.append(
                f"Partial fill: {d.name} — only {d.qty_to_fill} of {d.qty_requested} available."
            )
        status = "PARTIAL"
    else:
        status = "ACCEPT"

    # Human gate: large orders and khata beyond the credit limit always need a
    # shopkeeper decision, even when the stock and credit rules pass.
    if total_value > settings.LARGE_ORDER_LIMIT:
        reasons.append(
            f"Large order Rs {total_value:.0f} above Rs {settings.LARGE_ORDER_LIMIT:.0f} "
            "— shopkeeper approval required."
        )
    if customer.khata_balance + total_value > customer.credit_limit:
        reasons.append(
            f"Khata Rs {customer.khata_balance:.0f} plus order Rs {total_value:.0f} "
            f"exceeds credit limit Rs {customer.credit_limit:.0f} "
            "— shopkeeper approval required."
        )

    return DecisionResult(
        status=status,
        reasons=reasons,
        filled=filled,
        pending=pending,
        total_value=order_price.grand_total,
        needs_approval=True,       # all money-committing orders need approval
    )
