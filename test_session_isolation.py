import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine

from app import main
from app.database import get_session, get_session_id
from app.models import AuditEntry, Customer, Invoice, Order, Payment, PaymentStatus
from app.services.payment import PaymentService


class SessionIsolationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        now = datetime.now(timezone.utc)
        with Session(self.engine) as session:
            session.add(Customer(id="C-001", name="Test Shop"))
            session.add_all(
                [
                    Order(
                        id="ORD-A",
                        session_id="session-a",
                        customer_id="C-001",
                        total_value=50,
                        created_at=now,
                    ),
                    Order(
                        id="ORD-B",
                        session_id="session-b",
                        customer_id="C-001",
                        total_value=100,
                        created_at=now,
                    ),
                    Order(
                        id="ORD-OLD",
                        customer_id="C-001",
                        total_value=500,
                        created_at=now,
                    ),
                    Payment(
                        session_id="session-a",
                        customer_id="C-001",
                        order_id="ORD-A",
                        amount=20,
                        status=PaymentStatus.verified,
                        created_at=now,
                    ),
                    Payment(
                        session_id="session-b",
                        customer_id="C-001",
                        order_id="ORD-B",
                        amount=40,
                        status=PaymentStatus.verified,
                        created_at=now,
                    ),
                    AuditEntry(
                        session_id="session-a",
                        step="created",
                        order_id="ORD-A",
                    ),
                    AuditEntry(
                        session_id="session-b",
                        step="created",
                        order_id="ORD-B",
                    ),
                    Invoice(order_id="ORD-A", total=50, khata_amount=30),
                    Invoice(order_id="ORD-B", total=100, khata_amount=60),
                ]
            )
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def test_orders_payments_audit_and_summary_are_session_scoped(self):
        with Session(self.engine) as session:
            session.info["session_id"] = "session-a"

            orders = main.list_orders(session=session)
            payments = main.list_session_payments(session=session)
            audit = main.get_audit(session=session)
            summary = main.get_daily_summary(session=session)
            order = main.get_order("ORD-A", session=session)

            self.assertEqual([row["id"] for row in orders], ["ORD-A"])
            self.assertEqual([row["order_id"] for row in payments], ["ORD-A"])
            self.assertEqual([row["order_id"] for row in audit], ["ORD-A"])
            self.assertEqual(summary["orders"], 1)
            self.assertEqual(summary["order_value"], 50)
            self.assertEqual(summary["money_received"], 20)
            self.assertEqual(summary["khata_outstanding"], 30)
            self.assertEqual(order["id"], "ORD-A")
            with self.assertRaises(HTTPException) as raised:
                main.get_order("ORD-B", session=session)
            self.assertEqual(raised.exception.status_code, 404)

    def test_request_session_header_is_attached_to_database_session(self):
        dependency = get_session(
            SimpleNamespace(headers={"X-Session-ID": "session-a"})
        )
        session = next(dependency)
        try:
            self.assertEqual(get_session_id(session), "session-a")
        finally:
            dependency.close()

    def test_payment_submission_cannot_target_another_session_order(self):
        with Session(self.engine) as session:
            session.info["session_id"] = "session-b"
            result = PaymentService(session).record_simulated_payment(
                "ORD-A", 20, "UPI-CROSS-SESSION"
            )
        self.assertFalse(result["success"])
        self.assertIn("not found", result["error"])


if __name__ == "__main__":
    unittest.main()
