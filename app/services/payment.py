"""
payment.py — Payment verification and tracking.

Handles:
- Recording payment attempts
- Verifying payments via webhook or manual approval
- Duplicate detection
- Khata (credit) management
"""

from datetime import datetime, timedelta, timezone
from sqlmodel import Session, select
from app.models import Invoice, Payment, PaymentStatus, Order, Customer
from typing import Dict


class PaymentService:
    """Service for payment verification and tracking."""
    
    def __init__(self, session: Session):
        self.session = session
    
    # === PAYMENT RECORDING ===
    
    def record_payment_attempt(self, customer_id: str, order_id: str,
                              amount: float, reference: str = None,
                              mode: str = "unknown", notes: str = None) -> Payment:
        """
        Record a payment attempt (pending verification).
        
        Returns Payment object with status='pending'
        """
        payment = Payment(
            customer_id=customer_id,
            order_id=order_id,
            amount=amount,
            amount_received=amount,
            reference=reference,
            mode=mode,
            method=mode,
            status=PaymentStatus.pending,
            notes=notes,
            date=datetime.now(timezone.utc)
        )
        
        self.session.add(payment)
        self.session.commit()
        return payment
    
    def get_payment(self, payment_id: int) -> Payment:
        """Get payment by ID."""
        return self.session.get(Payment, payment_id)
    
    def get_payments_for_order(self, order_id: str):
        """Get all payments for an order."""
        query = select(Payment).where(Payment.order_id == order_id)
        return self.session.exec(query).all()
    
    def get_pending_payments(self):
        """Get all pending (unverified) payments."""
        query = select(Payment).where(Payment.status == PaymentStatus.pending)
        return self.session.exec(query).all()
    
    # === DUPLICATE DETECTION ===
    
    def check_duplicate_payment(self, reference: str, amount: float,
                               within_minutes: int = 10) -> bool:
        """
        Check if same payment reference was already recorded.
        
        Returns True if duplicate found (payment should be rejected).
        """
        time_window = datetime.now(timezone.utc) - timedelta(minutes=within_minutes)
        
        query = select(Payment).where(
            (Payment.reference == reference) &
            (Payment.amount == amount) &
            (Payment.created_at >= time_window) &
            (Payment.status.in_([PaymentStatus.verified, PaymentStatus.received]))
        )
        
        duplicate = self.session.exec(query).first()
        return duplicate is not None
    
    # === PAYMENT VERIFICATION ===
    
    def verify_payment(self, payment_id: int, verified_by: str = "system") -> Payment:
        """
        Mark payment as verified (usually by webhook or admin approval).
        """
        payment = self.session.get(Payment, payment_id)
        if not payment:
            raise ValueError(f"Payment {payment_id} not found")
        
        # Check for duplicates
        if self.check_duplicate_payment(payment.reference or "", payment.amount):
            payment.status = PaymentStatus.pending  # Keep pending, don't verify
            self.session.add(payment)
            self.session.commit()
            raise ValueError(f"Duplicate payment detected: {payment.reference}")
        
        payment.status = PaymentStatus.verified
        self.session.add(payment)
        self.session.commit()
        
        # Update customer's outstanding balance if order exists
        if payment.order_id:
            self._update_customer_balance(payment.customer_id, payment.order_id)
        
        return payment
    
    def reject_payment(self, payment_id: int, reason: str = None) -> Payment:
        """
        Reject a payment attempt.
        """
        payment = self.session.get(Payment, payment_id)
        if not payment:
            raise ValueError(f"Payment {payment_id} not found")
        
        payment.status = PaymentStatus.rejected
        if reason:
            payment.notes = f"Rejected: {reason}"
        
        self.session.add(payment)
        self.session.commit()
        return payment
    
    # === KHATA (CREDIT) MANAGEMENT ===
    
    def process_partial_payment(self, customer_id: str, order_id: str,
                               amount_now: float, amount_khata: float = 0):
        """
        Handle payment split (some now, some on khata/credit).
        
        Returns:
        {
            "payment_now": Payment object,
            "amount_now": float,
            "amount_khata": float,
            "new_balance": float
        }
        """
        # Record payment for 'now' amount
        payment_now = self.record_payment_attempt(
            customer_id=customer_id,
            order_id=order_id,
            amount=amount_now,
            mode="cash" if amount_now > 0 else "khata",
            notes="Part of split payment"
        )
        
        # Update customer khata balance
        customer = self.session.get(Customer, customer_id)
        if customer:
            customer.outstanding += amount_khata
            customer.khata_balance = customer.outstanding
            self.session.add(customer)
        
        self.session.commit()
        
        return {
            "payment_now": payment_now,
            "amount_now": amount_now,
            "amount_khata": amount_khata,
            "new_balance": customer.outstanding if customer else amount_khata
        }

    def propose_partial_payment(
        self,
        customer_id: str,
        order_id: str,
        amount_now: float,
        order_total: float,
    ) -> Dict:
        """Persist a payment/khata split proposal without applying it before confirmation."""
        if amount_now < 0 or order_total < 0 or amount_now > order_total:
            raise ValueError("Payment split must be between zero and the order total")

        order = self.session.get(Order, order_id)
        if not order or order.customer_id != customer_id:
            raise ValueError("Order does not belong to the matched customer")

        amount_khata = round(order_total - amount_now, 2)
        invoice = self.session.exec(
            select(Invoice).where(Invoice.order_id == order_id)
        ).first()
        if invoice and invoice.status in {"paid", "cancelled"}:
            raise ValueError("Cannot propose a split for a closed invoice")

        if not invoice:
            invoice = Invoice(order_id=order_id, total=order_total)
        invoice.total = order_total
        invoice.paid_amount = 0
        invoice.khata_amount = amount_khata
        invoice.status = "awaiting_confirmation"
        self.session.add(invoice)

        payment = self.session.exec(
            select(Payment)
            .where(
                Payment.order_id == order_id,
                Payment.status == PaymentStatus.pending,
                Payment.notes.like("split proposal:%"),
            )
            .order_by(Payment.created_at.desc())
        ).first()
        if not payment:
            payment = Payment(
                customer_id=customer_id,
                order_id=order_id,
                amount=amount_now,
                amount_received=0,
                mode="unknown",
                method="unknown",
                status=PaymentStatus.pending,
                notes="",
                date=datetime.now(timezone.utc),
            )
        payment.amount = amount_now
        payment.amount_received = 0
        payment.notes = (
            f"split proposal: pay_now={amount_now:.2f}; "
            f"khata={amount_khata:.2f}; awaiting customer confirmation"
        )
        self.session.add(payment)
        self.session.commit()

        return {
            "payment": payment,
            "pay_now": amount_now,
            "khata": amount_khata,
            "status": invoice.status,
        }
    
    def _update_customer_balance(self, customer_id: str, order_id: str):
        """
        Internal: Update customer balance after payment verification.
        """
        customer = self.session.get(Customer, customer_id)
        if not customer:
            return
        
        # Get total verified payments for this order
        query = select(Payment).where(
            (Payment.order_id == order_id) &
            (Payment.status == PaymentStatus.verified)
        )
        verified_payments = self.session.exec(query).all()
        total_verified = sum(p.amount for p in verified_payments)
        
        # Get order total
        order = self.session.get(Order, order_id)
        if order and total_verified > 0:
            # Reduce outstanding by verified amount
            customer.outstanding = max(0, customer.outstanding - total_verified)
            customer.khata_balance = customer.outstanding
            
            # Check if overdue
            if customer.outstanding > 0:
                # TODO: Calculate overdue_days based on due_date
                pass
            
            self.session.add(customer)
            self.session.commit()
    
    def get_customer_balance(self, customer_id: str) -> Dict:
        """Get customer's payment status."""
        customer = self.session.get(Customer, customer_id)
        if not customer:
            raise ValueError(f"Customer {customer_id} not found")
        
        # Get unpaid orders
        unpaid_query = select(Order).where(
            (Order.customer_id == customer_id) &
            (Order.status.not_in(["cancelled", "rejected"]))
        )
        unpaid_orders = self.session.exec(unpaid_query).all()
        
        return {
            "customer_id": customer_id,
            "name": customer.name,
            "credit_limit": customer.credit_limit,
            "outstanding": customer.outstanding,
            "available_credit": customer.available_credit(),
            "overdue_days": customer.overdue_days,
            "overdue_amount": customer.overdue_amount,
            "unpaid_orders": len(unpaid_orders),
            "can_place_order": customer.outstanding < customer.credit_limit
        }
    
    # === WEBHOOK HANDLER ===
    
    def handle_payment_webhook(self, order_id: str, amount: float,
                              reference: str, status_code: str = "success") -> Dict:
        """
        Handle payment webhook from payment gateway (Razorpay, UPI, etc).
        
        status_code: "success", "failed", "pending"
        """
        
        # Get order
        order = self.session.get(Order, order_id)
        if not order:
            return {"success": False, "error": f"Order {order_id} not found"}
        
        # Validate amount
        if order.total_value and amount != order.total_value:
            return {
                "success": False,
                "error": f"Amount mismatch. Expected {order.total_value}, got {amount}"
            }
        
        # Check for duplicates
        if self.check_duplicate_payment(reference, amount):
            return {
                "success": False,
                "error": "Duplicate payment detected"
            }
        
        # Record payment
        payment = self.record_payment_attempt(
            customer_id=order.customer_id,
            order_id=order_id,
            amount=amount,
            reference=reference,
            mode="gateway",
            notes=f"Webhook: {status_code}"
        )
        
        # Verify if successful
        if status_code == "success":
            self.verify_payment(payment.id, verified_by="webhook")
            return {
                "success": True,
                "payment_id": payment.id,
                "status": "verified"
            }
        elif status_code == "pending":
            return {
                "success": True,
                "payment_id": payment.id,
                "status": "pending"
            }
        else:
            self.reject_payment(payment.id, reason="Gateway rejected")
            return {
                "success": False,
                "payment_id": payment.id,
                "error": "Payment rejected by gateway"
            }
