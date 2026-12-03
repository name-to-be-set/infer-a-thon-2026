"""Part 8 — low stock, distributor recommendation and restock lifecycle."""

import unittest

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from app.models import (
    AuditEntry,
    Catalogue,
    Distributor,
    DistributorProduct,
    RestockOrder,
    RestockOrderStatus,
    StockEvent,
    StockEventType,
)
from app.services.distributor import DistributorService


class DistributorTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as session:
            session.add_all([
                Catalogue(id=1, sku="MAG-12PK", name="Maggi Masala 12-pack",
                          price=12, unit_price=12, stock=2, stock_qty=2,
                          low_stock_threshold=10),
                Catalogue(id=2, sku="SURF-1KG", name="Surf Excel 1kg",
                          price=99, unit_price=99, stock=20, stock_qty=20,
                          low_stock_threshold=5),
                Distributor(id=1, name="Reliable Supply Co", phone="9000000001",
                            reliability_score=9, lead_time_days=5, is_active=True),
                Distributor(id=2, name="Fast But Risky", phone="9000000002",
                            reliability_score=6, lead_time_days=1, is_active=True),
                DistributorProduct(id=1, distributor_id=1, sku="MAG-12PK",
                                   supplier_price=10),
                DistributorProduct(id=2, distributor_id=2, sku="MAG-12PK",
                                   supplier_price=9),
            ])
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def _service(self, session):
        return DistributorService(session)

    def _draft(self, session, qty=50):
        svc = self._service(session)
        order = svc.create_draft_restock_order(
            1, [{"sku": "MAG-12PK", "qty": qty}], user_id="owner"
        )
        order_id = order.id
        return order_id

    def _audit_steps(self, session):
        return [a.step for a in session.exec(select(AuditEntry)).all()]

    # 1 ── low stock detected ──────────────────────────────────────────────────
    def test_low_stock_detected(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            alerts = svc.check_low_stock_items()
            low_audit = session.exec(
                select(AuditEntry).where(AuditEntry.step == "low_stock_check")
            ).first()

        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["sku"], "MAG-12PK")
        self.assertEqual(alerts[0]["shortage"], 8)
        self.assertIsNotNone(low_audit)
        self.assertIn("MAG-12PK", low_audit.output_summary)

    # 2 ── best distributor chosen ─────────────────────────────────────────────
    def test_best_distributor_chosen(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            new_dist = svc.add_distributor(
                name="Cheap but unreliable", phone="9000000003",
                reliability_score=4, lead_time_days=1,
            )
            new_id = new_dist.id
            svc.add_supplier_product(new_id, "MAG-12PK", 8)
            best = svc.suggest_best_distributor("MAG-12PK")
            best_id = best.id
            steps = self._audit_steps(session)

        self.assertEqual(best_id, 1)  # reliability 9 wins over faster/cheaper rivals
        self.assertIn("distributor_added", steps)
        self.assertIn("supplier_product_mapped", steps)
        self.assertIn("distributor_recommended", steps)

    # 3 ── lifecycle works ─────────────────────────────────────────────────────
    def test_restock_lifecycle_draft_approved_sent_received(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            order_id = self._draft(session)
            self.assertEqual(
                session.get(RestockOrder, order_id).status,
                RestockOrderStatus.draft,
            )
            with self.assertRaises(ValueError):
                svc.receive_restock_order(order_id)

            svc.approve_restock_order(order_id, user_id="owner")
            with self.assertRaises(ValueError):
                svc.approve_restock_order(order_id)

            svc.send_restock_order(order_id)
            svc.receive_restock_order(order_id, {"MAG-12PK": 50})
            final = session.get(RestockOrder, order_id).status
            steps = self._audit_steps(session)

        self.assertEqual(final, RestockOrderStatus.received)
        for step in ("restock_draft", "restock_approved", "restock_sent",
                     "restock_received"):
            self.assertIn(step, steps)

    # 4 ── stock updates on receive ────────────────────────────────────────────
    def test_stock_updates_on_receive_with_stock_event(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            order_id = self._draft(session, qty=40)
            svc.approve_restock_order(order_id)
            svc.send_restock_order(order_id)

            before = session.get(Catalogue, "MAG-12PK").stock
            svc.receive_restock_order(order_id, {"MAG-12PK": 40})
            after = session.get(Catalogue, "MAG-12PK").stock
            events = session.exec(
                select(StockEvent).where(
                    StockEvent.sku == "MAG-12PK",
                    StockEvent.event_type == StockEventType.restock,
                    StockEvent.order_id == str(order_id),
                )
            ).all()
            item = svc.get_restock_items(order_id)[0]

        self.assertEqual(before, 2)
        self.assertEqual(after, 42)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].quantity_change, 40)
        self.assertEqual(events[0].quantity_after, 42)
        self.assertEqual(item.qty_received, 40)

    # 5 ── cancel works ────────────────────────────────────────────────────────
    def test_cancel_works_at_any_point_before_receipt(self):
        with Session(self.engine) as session:
            svc = self._service(session)
            cancelled_ids = []

            draft_id = self._draft(session)
            svc.cancel_restock_order(draft_id)
            cancelled_ids.append(draft_id)

            approved_id = self._draft(session)
            svc.approve_restock_order(approved_id)
            svc.cancel_restock_order(approved_id)
            cancelled_ids.append(approved_id)

            sent_id = self._draft(session)
            svc.approve_restock_order(sent_id)
            svc.send_restock_order(sent_id)
            svc.cancel_restock_order(sent_id)
            cancelled_ids.append(sent_id)

            statuses = [
                session.get(RestockOrder, oid).status for oid in cancelled_ids
            ]
            cancels = session.exec(
                select(AuditEntry).where(AuditEntry.step == "restock_cancelled")
            ).all()

            received_id = self._draft(session)
            svc.approve_restock_order(received_id)
            svc.send_restock_order(received_id)
            svc.receive_restock_order(received_id)
            with self.assertRaises(ValueError):
                svc.cancel_restock_order(received_id)

        self.assertEqual(statuses, [RestockOrderStatus.cancelled] * 3)
        self.assertEqual(len(cancels), 3)


if __name__ == "__main__":
    unittest.main()
