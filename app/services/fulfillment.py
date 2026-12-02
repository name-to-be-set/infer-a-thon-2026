"""
fulfillment.py — Calculate real delivery plans based on actual stock.

This fixes the hard-coded replies by computing ACTUAL delivery dates
for each item based on current stock and incoming deliveries.
"""

from datetime import datetime
from sqlmodel import Session, select
from app.models import Catalogue, Incoming, StockEvent, StockEventType
from typing import Dict, List


class FulfillmentService:
    """Calculate realistic fulfillment plans for orders."""
    
    def __init__(self, session: Session):
        self.session = session
    
    def plan_fulfillment(self, sku: str, qty_ordered: float) -> Dict:
        """
        Calculate real delivery plan for an item.
        
        Returns:
        {
            "sku": "MAG-12",
            "name": "Maggi 2-min Noodles",
            "qty_ordered": 100,
            "fulfillment": [
                {"date": "today", "qty": 40, "source": "current_stock"},
                {"date": "tomorrow", "qty": 30, "source": "incoming"},
                {"date": "2024-12-15", "qty": 30, "source": "incoming"}
            ],
            "total_fulfilled": 100,
            "total_pending": 0,
            "unavailable": 0
        }
        """
        
        product = self.session.get(Catalogue, sku)
        if not product:
            return {
                "error": f"Product {sku} not found",
                "sku": sku,
                "qty_ordered": qty_ordered,
                "fulfillment": [],
                "total_fulfilled": 0,
                "total_pending": qty_ordered,
                "unavailable": qty_ordered
            }
        
        fulfillment = []
        total_fulfilled = 0
        qty_remaining = qty_ordered
        today = datetime.now().date()
        
        # Step 1: Use current stock
        if product.stock > 0:
            qty_now = min(product.stock, qty_remaining)
            fulfillment.append({
                "date": "today",
                "qty": qty_now,
                "source": "current_stock"
            })
            total_fulfilled += qty_now
            qty_remaining -= qty_now
        
        # Step 2: Use scheduled supplier deliveries from the database.
        if qty_remaining > 0:
            incoming_rows = self.session.exec(
                select(Incoming)
                .where(Incoming.product_id == product.id)
                .order_by(Incoming.expected_date)
            ).all()
            deliveries = [
                (incoming.expected_date.date(), incoming.qty, "incoming")
                for incoming in incoming_rows
                if incoming.expected_date.date() >= today and incoming.qty > 0
            ]

            # Keep supporting legacy future restock events where no delivery
            # schedule has been entered in the Incoming table.
            if not deliveries:
                events = self.session.exec(
                    select(StockEvent)
                    .where(
                        (StockEvent.sku == sku)
                        & (StockEvent.event_type == StockEventType.restock)
                    )
                    .order_by(StockEvent.created_at)
                ).all()
                deliveries = [
                    (event.created_at.date(), event.quantity_change, "restock")
                    for event in events
                    if event.created_at.date() >= today and event.quantity_change > 0
                ]

            for delivery_date, delivery_qty, source in deliveries:
                if qty_remaining <= 0:
                    break

                qty_from_event = min(delivery_qty, qty_remaining)
                days_until_delivery = (delivery_date - today).days
                if days_until_delivery == 0:
                    date_label = "today"
                elif days_until_delivery == 1:
                    date_label = "tomorrow"
                else:
                    date_label = delivery_date.isoformat()
                
                fulfillment.append({
                    "date": date_label,
                    "qty": qty_from_event,
                    "source": source,
                })
                
                total_fulfilled += qty_from_event
                qty_remaining -= qty_from_event
        
        return {
            "sku": sku,
            "name": product.name,
            "unit": product.unit,
            "unit_price": product.price,
            "qty_ordered": qty_ordered,
            "fulfillment": fulfillment,
            "total_fulfilled": total_fulfilled,
            "total_pending": qty_remaining,
            "fulfillment_percentage": (total_fulfilled / qty_ordered * 100) if qty_ordered > 0 else 0
        }
    
    def plan_fulfillment_multiple(self, items: List[Dict]) -> Dict:
        """
        Calculate fulfillment for multiple items in an order.
        
        items = [
            {"sku": "MAG-12", "qty": 100},
            {"sku": "CHIPS-50", "qty": 50}
        ]
        """
        fulfillment_plans = {}
        total_fulfilled = 0
        total_pending = 0
        
        for item in items:
            sku = item["sku"]
            qty = item["qty"]
            
            plan = self.plan_fulfillment(sku, qty)
            fulfillment_plans[sku] = plan
            
            total_fulfilled += plan["total_fulfilled"]
            total_pending += plan["total_pending"]
        
        return {
            "items": fulfillment_plans,
            "total_ordered": sum(item["qty"] for item in items),
            "total_fulfilled": total_fulfilled,
            "total_pending": total_pending,
            "all_items_available": total_pending == 0
        }
    
    def format_fulfillment_message(self, plan: Dict, language: str = "hi-en") -> str:
        """
        Convert fulfillment plan to human-readable message.
        
        Example output:
        "Maggi 2-min (Rs 12/unit): 40 today, 30 tomorrow, 30 on Dec 15"
        """
        if "error" in plan:
            if language.startswith("hi"):
                return f"[NOT AVAILABLE] {plan['sku']} nahi hai hamare paas"
            else:
                return f"[NOT AVAILABLE] {plan['sku']} is not available"
        
        name = plan["name"]
        unit_price = plan["unit_price"]
        
        # Build delivery breakdown
        if not plan["fulfillment"]:
            if language.startswith("hi"):
                return f"[OUT OF STOCK] {name} bilkul stock nahi hai"
            else:
                return f"[OUT OF STOCK] {name} is completely out of stock"
        
        # Format each fulfillment
        fulfillment_parts = []
        for item in plan["fulfillment"]:
            date = item["date"]
            qty = item["qty"]
            
            if date == "today":
                if language.startswith("hi"):
                    fulfillment_parts.append(f"{qty} aaj")
                else:
                    fulfillment_parts.append(f"{qty} today")
            elif date == "tomorrow":
                if language.startswith("hi"):
                    fulfillment_parts.append(f"{qty} kal")
                else:
                    fulfillment_parts.append(f"{qty} tomorrow")
            else:
                fulfillment_parts.append(f"{qty} on {date}")
        
        fulfillment_str = ", ".join(fulfillment_parts)
        
        # Main message
        if language.startswith("hi"):
            msg = f"{name} (Rs {unit_price:g}/unit): {fulfillment_str}"
        else:
            msg = f"{name} (Rs {unit_price:g}/unit): {fulfillment_str}"
        
        # Add pending note if applicable
        if plan["total_pending"] > 0:
            if language.startswith("hi"):
                msg += f"\n[PENDING] {plan['total_pending']} unit ka wait karenge?"
            else:
                msg += f"\n[PENDING] OK to wait for {plan['total_pending']} more units?"
        
        return msg
    
    def format_full_order_fulfillment(self, items_plans: Dict,
                                     language: str = "hi-en") -> str:
        """Format complete order fulfillment message."""
        messages = []
        
        for plan in items_plans.values():
            msg = self.format_fulfillment_message(plan, language)
            messages.append(msg)
        
        return "\n\n".join(messages)
