"""Part 5 — payment verification, khata and duplicate protection."""

import unittest
from datetime import datetime, timezone

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from app.models import (
    AuditEntry,
    Catalogue,
    Customer,
    Invoice,
    Order,
    OrderStatus,
    Payment,
    PaymentStatus,
)
from app.services.payment import PaymentService


class PaymentVerificationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        now = datetime.now(timezone.utc)
        with Session(self.engine) as session:
            session.add_all([
                Catalogue(id=1, sku="MAG-12PK", name="Maggi", price=12,
                          unit_price=12, stock=100, stock_qty=100),
                Customer(id="C-001", name="Ramesh Store", credit_limit=5000,
                         outstanding=100, khata_balance=100),
                Order(id="ORD-1", customer_id="C-001", buyer_raw="Ramesh Store",
                      total_value=1200, status=OrderStatus.awaiting_payment),
                Order(id="ORD-CANCEL", customer_id="C-001", total_value=500,
                      status=OrderStatus.cancelled, cancelled_at=now),
            ])
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def _service(self, session):
        return PaymentService(session)

    def _latest_payment(self, session, order_id="ORD-1"):
        return session.exec(
            select(Payment)
            .where(Payment.order_id == order_id)
            .order_by(Payment.created_at.desc())
        ).first()

    def _alerts(self, session):
        return [
            a.error_message or a.output_summary or ""
            for a in session.exec(
                select(AuditEntry).where(AuditEntry.step == "shopkeeper_alert")
            ).all()
        ]

    def test_duplicate_reference_is_blocked_and_shopkeeper_alerted(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            first = svc.handle_payment_webhook("ORD-1", 1200, "UPI-DUP", "success")
            second = svc.handle_payment_webhook("ORD-1", 1200, "UPI-DUP", "success")

            payments = svc.get_payments_for_order("ORD-1")
            alerts = self._alerts(session)
            customer = session.get(Customer, "C-001")

        self.assertTrue(first["success"])
        self.assertFalse(second["success"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(len(payments), 1)
        self.assertEqual(payments[0].status, PaymentStatus.verified)
        self.assertEqual(customer.outstanding, 0)
        self.assertTrue(any("Duplicate" in a for a in alerts))

    def test_gateway_retry_of_same_reference_and_amount_is_rejected(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            svc.handle_payment_webhook("ORD-1", 1200, "UPI-RETRY", "pending")
            retry = svc.handle_payment_webhook("ORD-1", 1200, "UPI-RETRY", "success")
            payments = svc.get_payments_for_order("ORD-1")

        self.assertFalse(retry["success"])
        self.assertTrue(retry["duplicate"])
        self.assertEqual(len(payments), 1)
        self.assertEqual(payments[0].status, PaymentStatus.pending)

    def test_partial_payment_is_recorded_and_invoice_shows_remainder(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            result = svc.handle_payment_webhook("ORD-1", 500, "UPI-PART", "success")
            payment = self._latest_payment(session)
            invoice = session.exec(
                select(Invoice).where(Invoice.order_id == "ORD-1")
            ).first()
            alerts = self._alerts(session)

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["remainder"], 700)
        self.assertEqual(result["next_action"], "ask_remainder")
        self.assertEqual(payment.status, PaymentStatus.partial)
        self.assertEqual(invoice.paid_amount, 500)
        self.assertEqual(invoice.khata_amount, 700)
        self.assertEqual(invoice.status, "partial")
        self.assertTrue(any("PARTIAL PAYMENT" in a for a in alerts))

    def test_overpayment_is_capped_and_flagged_for_shopkeeper(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            result = svc.handle_payment_webhook("ORD-1", 1400, "UPI-OVER", "success")
            invoice = session.exec(
                select(Invoice).where(Invoice.order_id == "ORD-1")
            ).first()
            customer = session.get(Customer, "C-001")
            alerts = self._alerts(session)

        self.assertEqual(result["overpaid"], 200)
        self.assertTrue(result["shopkeeper_alert"])
        self.assertEqual(invoice.paid_amount, 1200)
        self.assertEqual(invoice.khata_amount, 0)
        self.assertEqual(customer.outstanding, 0)
        self.assertTrue(any("OVERPAYMENT" in a for a in alerts))

    def test_payment_on_cancelled_order_is_flagged_for_refund(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            result = svc.handle_payment_webhook("ORD-CANCEL", 500, "UPI-LATE", "success")
            payment = self._latest_payment(session, "ORD-CANCEL")
            customer = session.get(Customer, "C-001")
            alerts = self._alerts(session)

        self.assertFalse(result["success"])
        self.assertTrue(result["refund_required"])
        self.assertEqual(payment.status, PaymentStatus.pending)
        self.assertEqual(customer.outstanding, 100)
        self.assertTrue(any("REFUND REQUIRED" in a for a in alerts))

    def test_failed_payment_is_rejected_and_order_stays_awaiting_payment(self):
        with Session(self.engine) as session:
            order = session.get(Order, "ORD-1")
            order.status = OrderStatus.approved
            session.add(order)
            session.commit()

            svc = self._service(session)
            result = svc.handle_payment_webhook("ORD-1", 1200, "UPI-FAIL", "failed")
            payment = self._latest_payment(session)
            order = session.get(Order, "ORD-1")

        self.assertFalse(result["success"])
        self.assertTrue(result["customer_apology"])
        self.assertEqual(payment.status, PaymentStatus.rejected)
        self.assertEqual(order.status, OrderStatus.awaiting_payment)

    def test_screenshot_only_payment_is_never_auto_approved(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            saved = svc.record_simulated_payment(
                "ORD-1", 1200, "UPI-SHOT", proof_image="fake-screenshot.png",
                payer_upi_id="buyer@bank",
            )
            payment = svc.get_payment(saved["payment_id"])
            payment_status = payment.status
            payment_notes = payment.notes
            payer_upi_id = payment.payer_upi_id
            customer = session.get(Customer, "C-001")
            outstanding_before = customer.outstanding
            alerts = self._alerts(session)

            duplicate = svc.record_simulated_payment(
                "ORD-1", 1200, "UPI-SHOT", proof_image="another.png"
            )

        self.assertTrue(saved["success"])
        self.assertEqual(saved["status"], "pending")
        self.assertFalse(saved["auto_verified"])
        self.assertEqual(payment_status, PaymentStatus.pending)
        self.assertIn("screenshot", payment_notes)
        self.assertEqual(payer_upi_id, "buyer@bank")
        self.assertEqual(outstanding_before, 100)
        self.assertTrue(any("do not approve" in a.lower() for a in alerts))
        self.assertTrue(duplicate["duplicate"])

        # Only the provider webhook may turn that pending attempt into money.
        with Session(self.engine) as session:
            svc = self._service(session)
            result = svc.handle_payment_webhook("ORD-1", 1200, "UPI-SHOT", "success")
            payment = self._latest_payment(session)
            customer = session.get(Customer, "C-001")

        self.assertEqual(result["status"], "verified")
        self.assertEqual(payment.status, PaymentStatus.verified)
        self.assertEqual(customer.outstanding, 0)

    def test_process_partial_payment_updates_invoice_and_khata(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            svc.process_partial_payment("C-001", "ORD-1", 500, 700)
            invoice = session.exec(
                select(Invoice).where(Invoice.order_id == "ORD-1")
            ).first()
            customer = session.get(Customer, "C-001")
            payment = self._latest_payment(session)

        self.assertEqual(invoice.paid_amount, 500)
        self.assertEqual(invoice.khata_amount, 700)
        self.assertEqual(invoice.status, "partial")
        self.assertEqual(customer.outstanding, 800)
        self.assertEqual(customer.khata_balance, 800)
        self.assertEqual(payment.amount, 500)


if __name__ == "__main__":
    unittest.main()
