"""
payment.py — Payment verification, khata and duplicate protection.

Be honest in the demo: the agent cannot see money inside a UPI app. A payment
is trusted only when the payment provider calls /webhook/payment. Chat/simulator
submissions are recorded as pending for the shopkeeper and are NEVER
auto-approved, even when a screenshot is attached (screenshots can be faked).
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from sqlmodel import Session, select

from app.database import get_session_id
from app.models import (
    AuditEntry,
    Customer,
    Invoice,
    Order,
    OrderStatus,
    Payment,
    PaymentStatus,
)


class PaymentService:
    """Service for payment verification and tracking."""

    def __init__(self, session: Session):
        self.session = session

    # === PAYMENT RECORDING ===

    def record_payment_attempt(
        self,
        customer_id: str,
        order_id: str,
        amount: float,
        reference: str = None,
        mode: str = "unknown",
        notes: str = None,
        status: PaymentStatus = PaymentStatus.pending,
        proof_image: Optional[str] = None,
        payer_upi_id: Optional[str] = None,
    ) -> Payment:
        """Record a payment attempt. Pending by default — never trusted as money."""
        order = self.session.get(Order, order_id) if order_id else None
        payment = Payment(
            session_id=(
                order.session_id if order else get_session_id(self.session)
            ),
            customer_id=customer_id,
            order_id=order_id,
            amount=amount,
            amount_received=amount,
            reference=reference,
            mode=mode,
            method=mode,
            status=status,
            notes=notes,
            proof_image=proof_image,
            payer_upi_id=(payer_upi_id or "").strip() or None,
            date=datetime.now(timezone.utc),
        )
        self.session.add(payment)
        self.session.commit()
        return payment

    def record_simulated_payment(
        self,
        order_id: str,
        amount: float,
        reference: str,
        proof_image: Optional[str] = None,
        payer_upi_id: Optional[str] = None,
    ) -> Dict:
        """Chat-side 'send payment' box: save an UNVERIFIED attempt for the shopkeeper."""
        order = self.session.get(Order, order_id)
        if not order or order.session_id != get_session_id(self.session):
            return {"success": False, "error": f"Order {order_id} not found"}

        amount = float(amount)
        if self.check_duplicate_payment(reference, amount) or self.find_pending_simulated_payment(
            order_id, amount, reference
        ):
            self._alert_shopkeeper(
                order_id,
                f"Duplicate UPI reference {reference} submitted in chat — rejected",
            )
            return {
                "success": False,
                "error": "Duplicate payment reference",
                "duplicate": True,
            }

        if proof_image:
            note = (
                f"simulator: chat submission; screenshot={proof_image}; "
                "screenshot is NOT proof — awaiting provider webhook"
            )
        else:
            note = "simulator: chat submission; awaiting provider webhook"

        payment = self.record_payment_attempt(
            customer_id=order.customer_id,
            order_id=order_id,
            amount=amount,
            reference=reference,
            mode="upi",
            notes=note,
            proof_image=proof_image,
            payer_upi_id=payer_upi_id,
        )
        if proof_image:
            self._alert_shopkeeper(
                order_id,
                f"Screenshot {proof_image} attached to {reference} — do not approve "
                "without the provider webhook",
            )
        return {
            "success": True,
            "payment_id": payment.id,
            "status": "pending",
            "auto_verified": False,
        }

    def find_pending_simulated_payment(
        self, order_id: str, amount: float, reference: str
    ) -> Optional[Payment]:
        """The pending chat attempt that a provider webhook is confirming."""
        if not reference:
            return None
        return self.session.exec(
            select(Payment)
            .where(
                Payment.order_id == order_id,
                Payment.reference == reference,
                Payment.amount == amount,
                Payment.status == PaymentStatus.pending,
                Payment.notes.like("simulator:%"),
            )
            .order_by(Payment.created_at.desc())
        ).first()

    def get_payment(self, payment_id: int) -> Payment:
        """Get payment by ID."""
        return self.session.get(Payment, payment_id)

    def get_payments_for_order(self, order_id: str):
        """Get all payments for an order."""
        return self.session.exec(
            select(Payment).where(Payment.order_id == order_id)
        ).all()

    def get_pending_payments(self):
        """All pending (unverified) payments — the shopkeeper's queue."""
        return self.session.exec(
            select(Payment).where(Payment.status == PaymentStatus.pending)
        ).all()

    # === DUPLICATE DETECTION ===

    def check_duplicate_payment(
        self,
        reference: str,
        amount: float,
        within_minutes: int = 10,
        exclude_payment_id: Optional[int] = None,
    ) -> bool:
        """
        A UPI reference is single-use. Reject it if:
          - it was already processed (verified / received / partial / rejected), or
          - a gateway retry of the same reference + amount arrives inside the window.
        A chat attempt still pending a webhook is NOT a duplicate — the webhook is
        the confirmation of that same attempt.
        """
        if not reference:
            return False

        processed = select(Payment).where(
            Payment.reference == reference,
            Payment.status.in_([
                PaymentStatus.verified,
                PaymentStatus.received,
                PaymentStatus.partial,
                PaymentStatus.rejected,
            ]),
        )
        retry = select(Payment).where(
            Payment.reference == reference,
            Payment.amount == amount,
            Payment.created_at >= datetime.now(timezone.utc)
            - timedelta(minutes=within_minutes),
            Payment.notes.like("Webhook:%"),
        )
        if exclude_payment_id is not None:
            processed = processed.where(Payment.id != exclude_payment_id)
            retry = retry.where(Payment.id != exclude_payment_id)

        return (
            self.session.exec(processed).first() is not None
            or self.session.exec(retry).first() is not None
        )

    # === SHOPKEEPER ALERTS ===

    def _alert_shopkeeper(self, order_id: str, message: str) -> AuditEntry:
        """Visible in /audit?step=shopkeeper_alert and on the dashboard."""
        alert = AuditEntry(
            step="shopkeeper_alert",
            actor="payment",
            order_id=order_id,
            output_summary=message,
            error_message=message,
            success=False,
        )
        self.session.add(alert)
        self.session.commit()
        return alert

    # === VERIFICATION ===

    def verify_payment(self, payment_id: int, verified_by: str = "system") -> Payment:
        """Mark a payment verified (only called after a trusted provider webhook)."""
        payment = self.session.get(Payment, payment_id)
        if not payment:
            raise ValueError(f"Payment {payment_id} not found")

        if self.check_duplicate_payment(
            payment.reference or "", payment.amount, exclude_payment_id=payment.id
        ):
            payment.status = PaymentStatus.pending
            self.session.add(payment)
            self.session.commit()
            raise ValueError(f"Duplicate payment detected: {payment.reference}")

        payment.status = PaymentStatus.verified
        payment.notes = f"{(payment.notes or '').strip('; ')}; verified by {verified_by}"
        self.session.add(payment)
        self.session.commit()

        if payment.order_id:
            self._update_customer_balance(payment.customer_id, payment.order_id)
        return payment

    def reject_payment(self, payment_id: int, reason: str = None) -> Payment:
        """Reject a payment attempt."""
        payment = self.session.get(Payment, payment_id)
        if not payment:
            raise ValueError(f"Payment {payment_id} not found")
        payment.status = PaymentStatus.rejected
        if reason:
            payment.notes = f"{(payment.notes or '').strip('; ')}; Rejected: {reason}"
        self.session.add(payment)
        self.session.commit()
        return payment

    # === KHATA (CREDIT) MANAGEMENT ===

    def process_partial_payment(
        self, customer_id: str, order_id: str, amount_now: float, amount_khata: float = 0
    ) -> Dict:
        """Split a payment: some cash now, the rest on khata. Update the invoice."""
        order = self.session.get(Order, order_id)
        total = float(order.total_value or 0) if order else 0.0
        order_total = round(float(amount_now) + float(amount_khata), 2)
        total = max(total, order_total)

        payment_now = self.record_payment_attempt(
            customer_id=customer_id,
            order_id=order_id,
            amount=amount_now,
            mode="cash" if amount_now > 0 else "khata",
            notes="Part of split payment",
        )

        invoice = self.session.exec(
            select(Invoice).where(Invoice.order_id == order_id)
        ).first()
        if not invoice:
            invoice = Invoice(order_id=order_id, total=total)
        invoice.total = total
        invoice.paid_amount = round(float(invoice.paid_amount or 0) + float(amount_now), 2)
        invoice.khata_amount = round(max(0.0, invoice.total - invoice.paid_amount), 2)
        invoice.status = "paid" if invoice.paid_amount >= invoice.total else "partial"
        self.session.add(invoice)

        customer = self.session.get(Customer, customer_id)
        if customer:
            customer.outstanding = round(
                float(customer.outstanding) + float(amount_khata), 2
            )
            customer.khata_balance = customer.outstanding
            self.session.add(customer)

        self.session.commit()
        return {
            "payment_now": payment_now,
            "amount_now": amount_now,
            "amount_khata": amount_khata,
            "new_balance": customer.outstanding if customer else amount_khata,
            "invoice": invoice,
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

    def _apply_to_ledger(self, customer_id: str, order_id: str, amount: float) -> Invoice:
        """Apply a received amount once: reduce outstanding and update the invoice."""
        order = self.session.get(Order, order_id)
        customer = self.session.get(Customer, customer_id)
        if not order or not customer:
            raise ValueError("Order or customer missing for ledger update")

        total = float(order.total_value or amount)
        invoice = self.session.exec(
            select(Invoice).where(Invoice.order_id == order_id)
        ).first()
        if not invoice:
            invoice = Invoice(order_id=order_id, total=total)

        already_applied = float(invoice.paid_amount or 0)
        new_paid = min(total, already_applied + max(0.0, float(amount)))
        delta = new_paid - already_applied
        if delta > 0:
            customer.outstanding = round(max(0.0, float(customer.outstanding) - delta), 2)
            customer.khata_balance = customer.outstanding
            self.session.add(customer)

        invoice.total = total
        invoice.paid_amount = round(new_paid, 2)
        invoice.khata_amount = round(max(0.0, total - new_paid), 2)
        invoice.status = "paid" if new_paid >= total else "partial"
        self.session.add(invoice)
        self.session.commit()
        return invoice

    def _update_customer_balance(self, customer_id: str, order_id: str):
        """Reduce outstanding by verified payments, capped at the order total."""
        verified = self.session.exec(
            select(Payment).where(
                Payment.order_id == order_id,
                Payment.status == PaymentStatus.verified,
            )
        ).all()
        if verified:
            self._apply_to_ledger(
                customer_id, order_id, sum(float(p.amount) for p in verified)
            )

    def get_customer_balance(self, customer_id: str) -> Dict:
        """Get customer's payment status."""
        customer = self.session.get(Customer, customer_id)
        if not customer:
            raise ValueError(f"Customer {customer_id} not found")

        unpaid_orders = self.session.exec(
            select(Order).where(
                Order.customer_id == customer_id,
                Order.session_id == get_session_id(self.session),
                Order.status.not_in(["cancelled", "rejected"]),
            )
        ).all()

        return {
            "customer_id": customer_id,
            "name": customer.name,
            "credit_limit": customer.credit_limit,
            "outstanding": customer.outstanding,
            "available_credit": customer.available_credit(),
            "overdue_days": customer.overdue_days,
            "overdue_amount": customer.overdue_amount,
            "unpaid_orders": len(unpaid_orders),
            "can_place_order": customer.outstanding < customer.credit_limit,
        }

    # === WEBHOOK HANDLER ===

    def handle_payment_webhook(
        self,
        order_id: str,
        amount: float,
        reference: str,
        status_code: str = "success",
    ) -> Dict:
        """
        Provider webhook — the only trusted confirmation of money received.

        status_code: "success" | "failed" | "pending"
        """
        order = self.session.get(Order, order_id)
        if not order:
            return {"success": False, "error": f"Order {order_id} not found"}

        amount = float(amount)
        expected = float(order.total_value or 0)

        # Payment for a dead order must never be applied — flag it for refund.
        if order.status in (OrderStatus.cancelled, OrderStatus.rejected) or order.cancelled_at:
            payment = self.record_payment_attempt(
                customer_id=order.customer_id,
                order_id=order_id,
                amount=amount,
                reference=reference,
                mode="gateway",
                notes="Webhook: refund flag — payment received on cancelled order",
                status=PaymentStatus.pending,
            )
            self._alert_shopkeeper(
                order_id,
                f"REFUND REQUIRED: Rs {amount:g} received for cancelled order "
                f"{order_id} (ref {reference})",
            )
            return {
                "success": False,
                "error": "Order is cancelled — payment flagged for refund",
                "refund_required": True,
                "payment_id": payment.id,
            }

        # Single-use reference. Alert the shopkeeper on any reuse.
        if self.check_duplicate_payment(reference, amount):
            self._alert_shopkeeper(
                order_id, f"Duplicate payment reference {reference} — rejected"
            )
            return {
                "success": False,
                "error": "Duplicate payment reference",
                "duplicate": True,
            }

        # A chat attempt with the same reference is the attempt being confirmed.
        payment = self.find_pending_simulated_payment(order_id, amount, reference)
        if payment:
            payment.notes = f"{(payment.notes or '').strip('; ')}; webhook: {status_code}"
            self.session.add(payment)
            self.session.commit()
        else:
            payment = self.record_payment_attempt(
                customer_id=order.customer_id,
                order_id=order_id,
                amount=amount,
                reference=reference,
                mode="gateway",
                notes=f"Webhook: {status_code}",
            )

        if status_code == "failed":
            self.reject_payment(payment.id, reason="Gateway rejected")
            # A failed attempt leaves the order waiting for payment.
            if order.status not in (
                OrderStatus.cancelled,
                OrderStatus.rejected,
                OrderStatus.completed,
            ):
                order.status = OrderStatus.awaiting_payment
                self.session.add(order)
                self.session.commit()
            return {
                "success": False,
                "payment_id": payment.id,
                "error": "Payment rejected by gateway",
                "customer_apology": True,
            }

        if status_code == "pending":
            return {"success": True, "payment_id": payment.id, "status": "pending"}

        # Only "success" from here — the provider says money really arrived.
        if expected and amount > expected:
            extra = round(amount - expected, 2)
            self._apply_to_ledger(order.customer_id, order_id, expected)
            payment.status = PaymentStatus.received
            payment.notes = f"{(payment.notes or '').strip('; ')}; overpayment Rs {extra:g}"
            self.session.add(payment)
            self.session.commit()
            self._alert_shopkeeper(
                order_id,
                f"OVERPAYMENT: Rs {extra:g} extra for order {order_id} "
                f"(ref {reference}) — refund or adjust against khata",
            )
            return {
                "success": True,
                "payment_id": payment.id,
                "status": "overpaid",
                "overpaid": extra,
                "shopkeeper_alert": True,
            }

        if expected and amount < expected:
            remainder = round(expected - amount, 2)
            self._apply_to_ledger(order.customer_id, order_id, amount)
            payment.status = PaymentStatus.partial
            payment.notes = (
                f"{(payment.notes or '').strip('; ')}; partial, "
                f"remainder Rs {remainder:g}"
            )
            self.session.add(payment)
            self.session.commit()
            self._alert_shopkeeper(
                order_id,
                f"PARTIAL PAYMENT: Rs {amount:g} of Rs {expected:g} received "
                f"(ref {reference}) — ask the customer about Rs {remainder:g} remaining",
            )
            return {
                "success": True,
                "payment_id": payment.id,
                "status": "partial",
                "amount": amount,
                "remainder": remainder,
                "next_action": "ask_remainder",
            }

        self.verify_payment(payment.id, verified_by="webhook")
        return {
            "success": True,
            "payment_id": payment.id,
            "status": "verified",
        }
