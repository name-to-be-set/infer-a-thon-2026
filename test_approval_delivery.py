"""Part 6 — approval gate, khata override and delivery requests."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

import app.database as db
from app.config import settings
from app.main import app
from app.models import (
    ApprovalState,
    AuditEntry,
    Catalogue,
    Customer,
    Delivery,
    Order,
    OrderItem,
    OrderStatus,
    OutboundMessage,
    Payment,
    PaymentStatus,
    StockEvent,
    StockEventType,
)
from app.pipeline import decide
from app.services import approval


class ApprovalDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as session:
            session.add_all([
                Catalogue(id=1, sku="MAG-12PK", name="Maggi", price=12,
                          unit_price=12, stock=100, stock_qty=100),
                Catalogue(id=2, sku="EXP-1", name="Expensive Box", price=6000,
                          unit_price=6000, stock=10, stock_qty=10),
                Customer(id="C-001", name="Ramesh Store", credit_limit=5000,
                         outstanding=100, khata_balance=100),
                Customer(id="C-LOW", name="Low Credit", credit_limit=500,
                         outstanding=0, khata_balance=100),
                Customer(id="C-GATE", name="Gate Customer", credit_limit=10000,
                         outstanding=0, khata_balance=4900),
            ])
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def _order(self, session, order_id, customer_id, total, verified=0.0,
               khata_by=None, sku="MAG-12PK", qty=10):
        session.add(Order(
            id=order_id,
            customer_id=customer_id,
            buyer_raw="Ramesh Store",
            total_value=total,
            status=OrderStatus.awaiting_payment,
            approval_state=ApprovalState.pending,
            needs_approval=True,
            khata_approved_by=khata_by,
        ))
        session.add(OrderItem(
            order_id=order_id,
            raw_text=f"{sku} {qty}",
            sku=sku,
            name="Maggi" if sku == "MAG-12PK" else "Expensive Box",
            qty_requested=qty,
            qty_filled=qty,
            unit_price=12 if sku == "MAG-12PK" else 6000,
        ))
        session.add(OutboundMessage(
            order_id=order_id,
            to_customer=customer_id,
            language="hi-en",
            text="Ji Ramesh, order confirm.",
            guard_verdict="pass",
            release_state="after_approval",
        ))
        if verified:
            session.add(Payment(
                customer_id=customer_id,
                order_id=order_id,
                amount=verified,
                amount_received=verified,
                mode="upi",
                status=PaymentStatus.verified,
            ))
        session.commit()

    def _deliveries(self, session, order_id):
        return session.exec(
            select(Delivery).where(Delivery.order_id == order_id)
        ).all()

    def _sold_events(self, session, order_id):
        return session.exec(
            select(StockEvent).where(
                StockEvent.order_id == order_id,
                StockEvent.event_type == StockEventType.sold,
            )
        ).all()

    def _blocked_alerts(self, session):
        return session.exec(
            select(AuditEntry).where(AuditEntry.step == "approval_blocked")
        ).all()

    def test_unverified_payment_never_creates_a_delivery(self):
        with Session(self.engine) as session:
            self._order(session, "ORD-UNPAID", "C-001", 1200)
            with self.assertRaises(ValueError) as error:
                approval.approve(session, "ORD-UNPAID", approved_by="owner")
            order = session.get(Order, "ORD-UNPAID")
            deliveries = self._deliveries(session, "ORD-UNPAID")
            alerts = self._blocked_alerts(session)

        self.assertIn("No verified payment", str(error.exception))
        self.assertEqual(deliveries, [])
        self.assertEqual(order.status, OrderStatus.awaiting_payment)
        self.assertTrue(alerts)
        self.assertEqual(alerts[0].actor, "owner")

    def test_khata_over_credit_limit_never_creates_a_delivery(self):
        with Session(self.engine) as session:
            self._order(session, "ORD-KHATA", "C-LOW", 1000, verified=200)
            with self.assertRaises(ValueError) as error:
                approval.approve(session, "ORD-KHATA", approved_by="owner")
            order = session.get(Order, "ORD-KHATA")
            deliveries = self._deliveries(session, "ORD-KHATA")
            stock = session.get(Catalogue, "MAG-12PK").stock

        self.assertIn("approve khata", str(error.exception))
        self.assertEqual(order.status, OrderStatus.awaiting_payment)
        self.assertEqual(deliveries, [])
        self.assertEqual(stock, 100)

        # Even with the override, the credit limit still blocks it.
        with Session(self.engine) as session:
            order = session.get(Order, "ORD-KHATA")
            order.khata_approved_by = "owner"
            session.add(order)
            session.commit()
            with self.assertRaises(ValueError) as over_limit:
                approval.approve(session, "ORD-KHATA", approved_by="owner")
            self.assertEqual(self._deliveries(session, "ORD-KHATA"), [])

        self.assertIn("exceeds the credit limit", str(over_limit.exception))

    def test_full_payment_creates_delivery_deducts_stock_and_releases_reply(self):
        with Session(self.engine) as session:
            self._order(session, "ORD-PAID", "C-001", 1200, verified=1200)
            result = approval.approve(session, "ORD-PAID", approved_by="Ramesh-bhai")

            order = session.get(Order, "ORD-PAID")
            deliveries = self._deliveries(session, "ORD-PAID")
            sold = self._sold_events(session, "ORD-PAID")
            stock = session.get(Catalogue, "MAG-12PK").stock
            message = session.exec(
                select(OutboundMessage).where(OutboundMessage.order_id == "ORD-PAID")
            ).first()
            audit = session.exec(
                select(AuditEntry).where(
                    AuditEntry.step == "approval",
                    AuditEntry.order_id == "ORD-PAID",
                )
            ).first()

        self.assertEqual(order.status, OrderStatus.approved)
        self.assertEqual(order.approved_by, "Ramesh-bhai")
        self.assertEqual(len(deliveries), 1)
        self.assertEqual(deliveries[0].partner, settings.DELIVERY_PARTNER)
        self.assertEqual(len(sold), 1)
        self.assertEqual(sold[0].quantity_change, -10)
        self.assertEqual(stock, 90)
        self.assertIsNotNone(message.sent_at)
        self.assertIn("Ramesh-bhai", audit.actor + audit.input_summary)
        self.assertEqual(result["new_status"], "approved")

    def test_shopkeeper_approved_khata_creates_delivery_within_limit(self):
        with Session(self.engine) as session:
            self._order(
                session, "ORD-OK-KHATA", "C-001", 1200,
                verified=200, khata_by="owner",
            )
            result = approval.approve(session, "ORD-OK-KHATA", approved_by="owner")
            deliveries = self._deliveries(session, "ORD-OK-KHATA")

        self.assertEqual(result["new_status"], "approved")
        self.assertEqual(len(deliveries), 1)
        self.assertEqual(session.exec(
            select(Order).where(Order.id == "ORD-OK-KHATA")
        ).one().status, OrderStatus.approved)

    def test_reject_cancels_without_deducting_stock_or_delivery(self):
        with Session(self.engine) as session:
            self._order(session, "ORD-REJECT", "C-001", 1200, verified=1200)
            approval.reject(session, "ORD-REJECT", rejected_by="owner", reason="changed mind")
            order = session.get(Order, "ORD-REJECT")
            deliveries = self._deliveries(session, "ORD-REJECT")
            sold = self._sold_events(session, "ORD-REJECT")
            stock = session.get(Catalogue, "MAG-12PK").stock

        self.assertEqual(order.status, OrderStatus.rejected)
        self.assertEqual(deliveries, [])
        self.assertEqual(stock, 100)
        self.assertEqual(sold, [])

    def test_complete_marks_delivered_without_second_stock_deduction(self):
        with Session(self.engine) as session:
            self._order(session, "ORD-COMPLETE", "C-001", 1200, verified=1200)
            approval.approve(session, "ORD-COMPLETE", approved_by="owner")
            approval.mark_completed(session, "ORD-COMPLETE", completed_by="owner")
            order = session.get(Order, "ORD-COMPLETE")
            stock = session.get(Catalogue, "MAG-12PK").stock
            sold = self._sold_events(session, "ORD-COMPLETE")

        self.assertEqual(order.status, OrderStatus.completed)
        self.assertEqual(stock, 90)
        self.assertEqual(len(sold), 1)

    def test_large_order_and_khata_above_limit_need_human_approval(self):
        with Session(self.engine) as session:
            decision = decide.decide(
                session=session,
                customer_id="C-GATE",
                matched_items=[{
                    "sku": "EXP-1", "name": "Expensive Box", "qty": 1,
                }],
                unmatched_items=[],
                ask_items=[],
            )

        self.assertTrue(decision.needs_approval)
        self.assertTrue(any("Large order" in r for r in decision.reasons))
        self.assertTrue(any("Khata" in r for r in decision.reasons))

    def test_http_approve_khata_action_creates_delivery(self):
        with Session(self.engine) as session:
            self._order(session, "ORD-HTTP", "C-001", 1200, verified=200)

        with patch.object(db, "engine", self.engine):
            client = TestClient(app)
            response = client.post(
                "/orders/ORD-HTTP/approve",
                json={"action": "approve_khata", "approved_by": "Owner"},
            )
            blocked = client.post(
                "/orders/ORD-UNKNOWN/approve",
                json={"action": "approve", "approved_by": "Owner"},
            )

        with Session(self.engine) as session:
            deliveries = self._deliveries(session, "ORD-HTTP")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["new_status"], "approved")
        self.assertEqual(len(deliveries), 1)
        self.assertEqual(blocked.status_code, 404)


if __name__ == "__main__":
    unittest.main()
