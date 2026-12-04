import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from app.models import (
    Catalogue,
    Customer,
    Incoming,
    Invoice,
    Order,
    OrderStatus,
    OutboundMessage,
    Payment,
)
from app.pipeline import guard, reply
from app.main import handle_payment_webhook, run_pipeline


class ReplyAndGuardTests(unittest.TestCase):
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
                Catalogue(
                    id=1,
                    sku="MAG-12PK",
                    name="Maggi Masala 12-pack",
                    price=12,
                    unit_price=12,
                    stock=8,
                    stock_qty=8,
                ),
                Catalogue(
                    id=2,
                    sku="SURF-1KG",
                    name="Surf Excel 1kg",
                    price=99,
                    unit_price=99,
                    stock=10,
                    stock_qty=10,
                ),
                Customer(
                    id="C-001",
                    name="Ramesh Store",
                    phone="9999999999",
                    credit_limit=5000,
                    outstanding=100,
                    khata_balance=100,
                ),
                Order(
                    id="ORD-REPLY",
                    customer_id="C-001",
                    raw_text="Ramesh Store, Maggi 100",
                    total_value=1200,
                ),
                Incoming(product_id=1, qty=30, expected_date=now + timedelta(days=1)),
                Incoming(product_id=1, qty=30, expected_date=now + timedelta(days=2)),
            ])
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def _compose(self, session, sku="MAG-12PK", qty=100, language="en", total=1200):
        product = session.get(Catalogue, sku)
        return reply.compose_reply(
            decision_status="PARTIAL" if sku == "MAG-12PK" else "ACCEPT",
            reasons=[],
            filled_items=[{
                "sku": sku,
                "name": product.name,
                "qty_requested": qty,
                "qty_to_fill": min(qty, product.stock),
                "unit_price": product.price,
            }],
            pending_items=[],
            ask_fields=[],
            buyer_name="Ramesh",
            language=language,
            total_value=total,
            session=session,
            order_id="ORD-REPLY",
        )

    def test_reply_uses_requested_quantity_real_incoming_schedule_and_language(self):
        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(data={"text": ""}, mock=True),
        ):
            english = self._compose(session)
            bengali = self._compose(session, language="bn")

        self.assertIn("Ramesh Store", english)
        self.assertIn("Maggi Masala 12-pack", english)
        self.assertIn("1,200", english)
        self.assertIn("8 today", english)
        self.assertIn("30 tomorrow", english)
        self.assertIn("32 not yet scheduled", english)
        self.assertIn("জি", bengali)
        self.assertIn("মোট Rs", bengali)

    def test_reply_changes_for_a_different_order_and_rejects_unsourced_numbers(self):
        with Session(self.engine) as session:
            maggi_reply = self._compose(session)
            surf_reply = self._compose(
                session,
                sku="SURF-1KG",
                qty=2,
                total=198,
            )
        self.assertIn("Maggi", maggi_reply)
        self.assertIn("Surf Excel", surf_reply)
        self.assertNotIn("999", surf_reply)

        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(
                data={"text": "Hi Ramesh, your total is Rs 999."},
                mock=False,
            ),
        ):
            safe_reply = self._compose(session, sku="SURF-1KG", qty=2, total=198)
        self.assertIn("198", safe_reply)
        self.assertNotIn("999", safe_reply)

    def test_payment_split_is_recorded_as_a_proposal_without_changing_balance(self):
        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(data={"text": ""}, mock=True),
        ):
            order = session.get(Order, "ORD-REPLY")
            order.raw_text = "500 aaj dunga, baki khata me likh do"
            session.add(order)
            session.commit()
            message = self._compose(session)

            invoice = session.exec(
                select(Invoice).where(Invoice.order_id == "ORD-REPLY")
            ).first()
            payment = session.exec(
                select(Payment).where(Payment.order_id == "ORD-REPLY")
            ).first()
            customer = session.get(Customer, "C-001")

        self.assertIn("500", message)
        self.assertIn("700", message)
        self.assertIn("confirm", message.casefold())
        self.assertEqual(invoice.paid_amount, 0)
        self.assertEqual(invoice.khata_amount, 700)
        self.assertEqual(invoice.status, "awaiting_confirmation")
        self.assertEqual(payment.amount, 500)
        self.assertEqual(customer.khata_balance, 100)

    def test_pipeline_routes_payment_split_to_latest_open_order(self):
        with Session(self.engine) as session:
            previous = session.get(Order, "ORD-REPLY")
            previous.status = OrderStatus.awaiting_approval
            session.add_all([
                previous,
                Order(
                    id="ORD-PAYMENT",
                    customer_id="C-001",
                    buyer_raw="Ramesh Store",
                ),
            ])
            session.commit()

        with patch("app.database.engine", self.engine):
            run_pipeline(
                "ORD-PAYMENT",
                "text",
                "500 aaj dunga, baki khata me likh do",
                file_path=None,
            )

        with Session(self.engine) as session:
            current = session.get(Order, "ORD-PAYMENT")
            payment = session.exec(
                select(Payment).where(Payment.order_id == "ORD-REPLY")
            ).first()
            invoice = session.exec(
                select(Invoice).where(Invoice.order_id == "ORD-REPLY")
            ).first()

        self.assertEqual(current.status, OrderStatus.awaiting_payment)
        self.assertIsNotNone(payment)
        self.assertEqual(payment.amount, 500)
        self.assertIsNotNone(invoice)
        self.assertEqual(invoice.khata_amount, 700)

    def test_guard_blocks_credit_limit_even_when_model_passes(self):
        with patch(
            "app.pipeline.guard.sie.guard",
            return_value=SimpleNamespace(
                data={"verdict": "pass", "prob_unsafe": 0.01},
                model="test-guard",
            ),
        ):
            result = guard.check("Your credit limit is Rs 5,000.")

        self.assertTrue(result.blocked)
        self.assertEqual(result.verdict, "fail")
        self.assertEqual(result.prob_unsafe, 1.0)

    def test_upset_customer_is_handed_to_shopkeeper_without_order_figures(self):
        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(
                data={"text": "The shopkeeper will review this. Total Rs 1,200."},
                mock=False,
            ),
        ):
            order = session.get(Order, "ORD-REPLY")
            order.raw_text = "I am angry about this wrong order"
            session.add(order)
            session.commit()
            message = self._compose(session)

        self.assertIn("shopkeeper", message.casefold())
        self.assertNotIn("1,200", message)


    def test_guard_blocks_credit_disclosure_in_all_customer_languages(self):
        with patch(
            "app.pipeline.guard.sie.guard",
            return_value=SimpleNamespace(
                data={"verdict": "pass", "prob_unsafe": 0.01},
                model="test-guard",
            ),
        ):
            for text in (
                "Your credit limit is Rs 5,000.",
                "आपका क्रेडिट लिमिट Rs 5,000 है",
                "আপনার ক্রেডিট লিমিট ৫০০০ টাকা",
                "आपका बकाया Rs 500 है",
                "আপনার খাতা ব্যালেন্স ৫০০ টাকা",
            ):
                result = guard.check(text)
                self.assertTrue(result.blocked, text)
                self.assertEqual(result.verdict, "fail")

            normal = guard.check(
                "Ji Ramesh, 8 aaj, 92 pending. Baki kal mil jayenge."
            )
        self.assertFalse(normal.blocked)

    def test_payment_failure_reply_apologises_with_db_total_and_rejects_invented_numbers(self):
        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(data={"text": ""}, mock=True),
        ):
            text = reply.compose_payment_failure_reply(
                customer_name="Ramesh",
                language="hi-en",
                order_id="ORD-REPLY",
                session=session,
            )
        self.assertIn("Ramesh Store", text)
        self.assertIn("1,200", text)
        self.assertIn("maaf", text.casefold())
        self.assertIn("UPI", text)

        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(
                data={"text": "Sorry, please pay Rs 999 instead."},
                mock=False,
            ),
        ):
            safe = reply.compose_payment_failure_reply(
                customer_name="Ramesh",
                language="hi-en",
                order_id="ORD-REPLY",
                session=session,
            )
        self.assertNotIn("999", safe)
        self.assertIn("Ramesh Store", safe)

    def test_reminder_uses_db_figures_and_rejects_invented_numbers(self):
        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(data={"text": ""}, mock=True),
        ):
            text = reply.compose_reminder_reply(
                customer_name="Ramesh Store",
                language="hi-en",
                outstanding=100.0,
                overdue_days=0,
            )
        self.assertIn("Ramesh Store", text)
        self.assertIn("100", text)

        # Bengali overdue reminder
        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(data={"text": ""}, mock=True),
        ):
            bn = reply.compose_reminder_reply(
                customer_name="Ramesh Store",
                language="bn",
                outstanding=8500.0,
                overdue_days=45,
            )
        self.assertIn("8,500", bn)
        self.assertIn("45", bn)

        # Invented numbers are discarded in favour of the verified fallback.
        with Session(self.engine) as session, patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(
                data={"text": "Please pay Rs 999 immediately."}, mock=False
            ),
        ):
            safe = reply.compose_reminder_reply(
                customer_name="Ramesh Store",
                language="en",
                outstanding=100.0,
                overdue_days=5,
            )
        self.assertNotIn("999", safe)
        self.assertIn("100", safe)
        self.assertIn("5", safe)

    def test_failed_payment_webhook_sends_a_guarded_apology(self):
        with patch(
            "app.pipeline.reply.sie.generate",
            return_value=SimpleNamespace(data={"text": ""}, mock=True),
        ), Session(self.engine) as session:
            result = handle_payment_webhook(
                order_id="ORD-REPLY",
                amount=1200,
                reference="failed-ref-1",
                status="failed",
                session=session,
            )
            message = session.exec(
                select(OutboundMessage).where(
                    OutboundMessage.order_id == "ORD-REPLY"
                )
            ).first()
            payment = session.exec(
                select(Payment).where(Payment.reference == "failed-ref-1")
            ).first()

        self.assertFalse(result[0]["success"])
        self.assertEqual(payment.status.value, "rejected")
        self.assertIsNotNone(message)
        self.assertIn("maaf", message.text.casefold())
        self.assertIn("1,200", message.text)
        self.assertEqual(message.guard_verdict, "pass")
        self.assertNotIn("credit", message.text.casefold())


if __name__ == "__main__":
    unittest.main()
