"""
distributor.py — Distributor and restock order management.
Handles supplier contacts, low-stock detection, and purchase orders.
"""

from datetime import datetime, timedelta
from sqlmodel import Session, select
from app.models import (
    Distributor, DistributorProduct, RestockOrder, RestockItem,
    Catalogue, RestockOrderStatus
)


class DistributorService:
    """Service for managing distributors and restock orders."""
    
    def __init__(self, session: Session):
        self.session = session
    
    # === DISTRIBUTOR MANAGEMENT ===
    
    def add_distributor(self, name: str, phone: str, contact_person: str = None,
                       email: str = None, address: str = None,
                       lead_time_days: int = 2, min_order_qty: float = 10,
                       reliability_score: int = 5):
        """Add a new distributor."""
        distributor = Distributor(
            name=name,
            phone=phone,
            contact_person=contact_person,
            email=email,
            address=address,
            lead_time_days=lead_time_days,
            min_order_qty=min_order_qty,
            reliability_score=reliability_score
        )
        self.session.add(distributor)
        self.session.commit()
        return distributor
    
    def get_all_distributors(self, active_only: bool = True):
        """Get list of all distributors."""
        query = select(Distributor)
        if active_only:
            query = query.where(Distributor.is_active == True)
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
            if hasattr(distributor, key) and key not in ['id', 'created_at']:
                setattr(distributor, key, value)
        
        distributor.updated_at = datetime.now()
        self.session.add(distributor)
        self.session.commit()
        return distributor
    
    def deactivate_distributor(self, distributor_id: int):
        """Mark distributor as inactive."""
        return self.update_distributor(distributor_id, is_active=False)
    
    # === PRODUCT-DISTRIBUTOR MAPPING ===
    
    def add_supplier_product(self, distributor_id: int, sku: str,
                            supplier_price: float, min_order_qty: float = None,
                            lead_time_days: int = None):
        """Map a product to a distributor."""
        distributor = self.session.get(Distributor, distributor_id)
        if not distributor:
            raise ValueError(f"Distributor {distributor_id} not found")
        
        # Check product exists
        product = self.session.get(Catalogue, sku)
        if not product:
            raise ValueError(f"Product {sku} not found in catalogue")
        
        # Check if mapping already exists
        existing = self.session.exec(
            select(DistributorProduct).where(
                (DistributorProduct.distributor_id == distributor_id) &
                (DistributorProduct.sku == sku)
            )
        ).first()
        
        if existing:
            # Update existing
            existing.supplier_price = supplier_price
            if min_order_qty:
                existing.min_order_qty = min_order_qty
            if lead_time_days:
                existing.lead_time_days = lead_time_days
            self.session.add(existing)
        else:
            # Create new
            supplier_prod = DistributorProduct(
                distributor_id=distributor_id,
                sku=sku,
                supplier_price=supplier_price,
                min_order_qty=min_order_qty,
                lead_time_days=lead_time_days
            )
            self.session.add(supplier_prod)
        
        self.session.commit()
        return supplier_prod
    
    def get_suppliers_for_product(self, sku: str):
        """Get all distributors who supply this product."""
        query = select(DistributorProduct).where(DistributorProduct.sku == sku)
        return self.session.exec(query).all()
    
    def get_supplier_price(self, distributor_id: int, sku: str) -> float:
        """Get supplier price for a product."""
        supplier_prod = self.session.exec(
            select(DistributorProduct).where(
                (DistributorProduct.distributor_id == distributor_id) &
                (DistributorProduct.sku == sku)
            )
        ).first()
        
        if not supplier_prod:
            raise ValueError(f"Distributor {distributor_id} doesn't supply {sku}")
        
        return supplier_prod.supplier_price
    
    # === LOW STOCK DETECTION ===
    
    def check_low_stock_items(self):
        """Find all items below their threshold."""
        low_stock_items = []
        
        products = self.session.exec(select(Catalogue)).all()
        
        for product in products:
            if product.stock < product.low_stock_threshold:
                low_stock_items.append({
                    "sku": product.sku,
                    "name": product.name,
                    "current_stock": product.stock,
                    "threshold": product.low_stock_threshold,
                    "shortage": product.low_stock_threshold - product.stock,
                    "unit": product.unit,
                    "price": product.price
                })
        
        return low_stock_items
    
    # === DISTRIBUTOR RECOMMENDATION ===
    
    def suggest_best_distributor(self, sku: str):
        """
        Find best distributor for a product.
        Criteria: reliability_score (high), lead_time_days (low)
        """
        suppliers = self.get_suppliers_for_product(sku)
        if not suppliers:
            return None
        
        # Score = (reliability_score * 10) - lead_time_days
        # Higher score is better
        best_supplier = max(
            suppliers,
            key=lambda s: (s.distributor.reliability_score * 10) - 
                         (s.lead_time_days or s.distributor.lead_time_days)
        )
        
        return best_supplier
    
    # === RESTOCK ORDER CREATION ===
    
    def create_draft_restock_order(self, distributor_id: int, items: list,
                                  user_id: str = "system", notes: str = None):
        """
        Create a draft restock order.
        
        items = [
            {"sku": "MAG-12", "qty": 100},
            {"sku": "CHIPS-50", "qty": 50}
        ]
        """
        distributor = self.session.get(Distributor, distributor_id)
        if not distributor:
            raise ValueError(f"Distributor {distributor_id} not found")
        
        total_cost = 0.0
        total_items = 0
        
        # Validate items and calculate cost
        for item in items:
            sku = item["sku"]
            qty = item["qty"]
            
            # Get supplier price
            supplier_prod = self.session.exec(
                select(DistributorProduct).where(
                    (DistributorProduct.distributor_id == distributor_id) &
                    (DistributorProduct.sku == sku)
                )
            ).first()
            
            if not supplier_prod:
                raise ValueError(f"Distributor doesn't supply {sku}")
            
            line_total = supplier_prod.supplier_price * qty
            total_cost += line_total
            total_items += qty
        
        # Calculate expected delivery date
        lead_time = distributor.lead_time_days or 2
        expected_delivery = datetime.now() + timedelta(days=lead_time)
        
        # Create order
        order = RestockOrder(
            distributor_id=distributor_id,
            created_by_user_id=user_id,
            status=RestockOrderStatus.draft,
            total_items_ordered=total_items,
            total_cost=total_cost,
            expected_delivery_date=expected_delivery,
            notes=notes
        )
        self.session.add(order)
        self.session.flush()  # Get order ID
        
        # Add line items
        for item in items:
            sku = item["sku"]
            qty = item["qty"]
            
            supplier_prod = self.session.exec(
                select(DistributorProduct).where(
                    (DistributorProduct.distributor_id == distributor_id) &
                    (DistributorProduct.sku == sku)
                )
            ).first()
            
            line_item = RestockItem(
                restock_order_id=order.id,
                sku=sku,
                qty_ordered=qty,
                unit_price=supplier_prod.supplier_price,
                line_total=supplier_prod.supplier_price * qty
            )
            self.session.add(line_item)
        
        self.session.commit()
        return order
    
    # === RESTOCK ORDER MANAGEMENT ===
    
    def get_pending_restock_orders(self):
        """Get all pending restock orders (draft, approved, sent)."""
        query = select(RestockOrder).where(
            RestockOrder.status.in_([
                RestockOrderStatus.draft,
                RestockOrderStatus.approved,
                RestockOrderStatus.sent
            ])
        )
        return self.session.exec(query).all()
    
    def get_restock_order(self, order_id: int):
        """Get specific restock order."""
        return self.session.get(RestockOrder, order_id)
    
    def get_restock_items(self, order_id: int):
        """Get line items for a restock order."""
        query = select(RestockItem).where(RestockItem.restock_order_id == order_id)
        return self.session.exec(query).all()
    
    def approve_restock_order(self, order_id: int, user_id: str = None):
        """Approve a draft restock order."""
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        
        if order.status != RestockOrderStatus.draft:
            raise ValueError(f"Can only approve draft orders, got {order.status}")
        
        order.status = RestockOrderStatus.approved
        order.approved_at = datetime.now()
        self.session.add(order)
        self.session.commit()
        return order
    
    def send_restock_order(self, order_id: int):
        """Mark restock order as sent to distributor."""
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        
        if order.status != RestockOrderStatus.approved:
            raise ValueError(f"Can only send approved orders, got {order.status}")
        
        order.status = RestockOrderStatus.sent
        order.sent_at = datetime.now()
        self.session.add(order)
        self.session.commit()
        return order
    
    def receive_restock_order(self, order_id: int, received_items: dict = None):
        """
        Mark restock order as received and update stock.
        
        received_items = {
            "MAG-12": 100,
            "CHIPS-50": 50
        }
        
        If received_items is None, assume all items received as ordered.
        """
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        
        if order.status != RestockOrderStatus.sent:
            raise ValueError(f"Can only receive sent orders, got {order.status}")
        
        order.status = RestockOrderStatus.received
        order.received_at = datetime.now()
        
        # Get line items
        line_items = self.session.exec(
            select(RestockItem).where(RestockItem.restock_order_id == order_id)
        ).all()
        
        # Update stock for each item
        for line_item in line_items:
            # Determine received quantity
            if received_items and line_item.sku in received_items:
                qty_received = received_items[line_item.sku]
            else:
                # Assume full delivery if not specified
                qty_received = line_item.qty_ordered
            
            line_item.qty_received = qty_received
            
            # Update product stock
            product = self.session.get(Catalogue, line_item.sku)
            if product:
                product.stock += qty_received
                product.stock_qty = product.stock
                product.updated_at = datetime.now()
                self.session.add(product)
            
            self.session.add(line_item)
        
        self.session.add(order)
        self.session.commit()
        return order
    
    def cancel_restock_order(self, order_id: int):
        """Cancel a restock order."""
        order = self.session.get(RestockOrder, order_id)
        if not order:
            raise ValueError(f"Restock order {order_id} not found")
        
        if order.status == RestockOrderStatus.received:
            raise ValueError("Cannot cancel received orders")
        
        order.status = RestockOrderStatus.cancelled
        self.session.add(order)
        self.session.commit()
        return order
