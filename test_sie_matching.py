"""Part 7 — Superlinked embed + rerank used visibly in matching."""

import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

import app.database as db
from app.main import run_pipeline
from app.models import (
    AuditEntry,
    Catalogue,
    Customer,
    Order,
    OrderItem,
    OrderStatus,
)
from app.pipeline import match


class SIEMatchingTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as session:
            session.add_all([
                Catalogue(
                    id=1, sku="MAG-12PK", name="Maggi Masala 12-pack", price=12,
                    unit_price=12, stock=40,
                    aliases=json.dumps([
                        "Maggi 12", "Maggi", "Maggi masala box", "Maggi 2 min",
                        "magi noodles", "Maggi noodles", "maggi 12 wala",
                    ]),
                ),
                Catalogue(
                    id=2, sku="SURF-1KG", name="Surf Excel 1kg", price=99,
                    unit_price=99, stock=20,
                    aliases=json.dumps(["Surf 1kg", "Surf exel", "Surf exel 1kg"]),
                ),
                Catalogue(
                    id=3, sku="SURF-EW-1KG", name="Surf Excel Easy Wash 1kg",
                    price=92, unit_price=92, stock=18,
                    aliases=json.dumps(["Surf easy wash", "Surf Easy 1kg"]),
                ),
                Catalogue(
                    id=4, sku="AATA-10KG", name="Aashirvaad Atta 10kg", price=420,
                    unit_price=420, stock=12,
                    aliases=json.dumps(["Aata 10kg", "aata 10 kg", "atta bada"]),
                ),
                Customer(
                    id="C-001", name="Sharma ji kirana",
                    aliases=json.dumps(["Sharma General Store"]),
                    credit_limit=20000, outstanding=100, khata_balance=100,
                ),
                Customer(
                    id="C-002", name="Gupta General Store",
                    aliases=json.dumps(["Gupta Provision"]),
                ),
                Order(
                    id="ORD-PAST", customer_id="C-001", buyer_raw="Sharma ji",
                    status=OrderStatus.completed, total_value=60,
                ),
                OrderItem(
                    order_id="ORD-PAST", raw_text="Maggi 12 wala 5",
                    sku="MAG-12PK", name="Maggi Masala 12-pack",
                    qty_requested=5, qty_filled=5, unit="box", unit_price=12,
                ),
            ])
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def test_five_messy_item_names_match_the_right_sku(self):
        cases = [
            ("maggi 2 min", "MAG-12PK"),
            ("magi noodles", "MAG-12PK"),
            ("maggi 12 wala", "MAG-12PK"),
            ("surf exel 1kg", "SURF-1KG"),
            ("aata 10 kg", "AATA-10KG"),
        ]
        with Session(self.engine) as session:
            for raw, expected_sku in cases:
                with self.subTest(raw=raw):
                    result = match.match_item(session, raw)
                    self.assertEqual(result.status, "matched")
                    self.assertEqual(result.best.sku, expected_sku)
                    self.assertGreaterEqual(result.confidence, 0.80)
                    self.assertIn("bge-m3", result.model_used)
                    self.assertIn("reranker", result.model_used)
                    self.assertEqual(result.source, "embed+rerank")

    def test_mock_mode_is_deterministic(self):
        with Session(self.engine) as session:
            first = match.match_item(session, "magi noodles")
            second = match.match_item(session, "magi noodles")
        self.assertEqual(first.confidence, second.confidence)
        self.assertEqual(first.best.sku, second.best.sku)
        self.assertIn("mock", first.model_used)

    def test_ambiguous_item_asks_one_question(self):
        with Session(self.engine) as session:
            result = match.match_item(session, "surf excel")
        self.assertEqual(result.status, "ask")
        self.assertIsNotNone(result.best)

    def test_unknown_item_is_no_match(self):
        with Session(self.engine) as session:
            result = match.match_item(session, "xyz unknown product")
        self.assertEqual(result.status, "no_match")

    def test_customer_name_matches_with_confidence(self):
        with Session(self.engine) as session:
            result = match.match_buyer(session, "Sharma ji")
        self.assertEqual(result.status, "matched")
        self.assertEqual(result.best.sku, "C-001")
        self.assertGreaterEqual(result.confidence, 0.80)
        self.assertIn("bge-m3", result.model_used)

    def test_repeat_order_reuses_past_items(self):
        with Session(self.engine) as session:
            result = match.match_repeat_order(
                session, "C-001", "Sharma ji, same as last time"
            )
        self.assertIsNotNone(result)
        self.assertEqual(result["order_id"], "ORD-PAST")
        self.assertEqual(result["items"][0]["sku"], "MAG-12PK")
        self.assertGreaterEqual(result["confidence"], 0.40)
        self.assertIn("reranker", result["model_used"])

    def test_pipeline_logs_sie_match_details_and_repeat_order(self):
        with Session(self.engine) as session:
            session.add(Order(
                id="ORD-REPEAT", customer_id="C-001", buyer_raw="Sharma ji",
                status=OrderStatus.received,
            ))
            session.commit()

        with patch.object(db, "engine", self.engine):
            run_pipeline(
                "ORD-REPEAT", "text", "Sharma ji, same as last time", file_path=None
            )

        with Session(self.engine) as session:
            items = session.exec(
                select(OrderItem).where(OrderItem.order_id == "ORD-REPEAT")
            ).all()
            audits = session.exec(
                select(AuditEntry).where(AuditEntry.order_id == "ORD-REPEAT")
            ).all()
            repeat = next((a for a in audits if a.step == "match_repeat"), None)
            item_match = next((a for a in audits if a.step == "match"), None)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].sku, "MAG-12PK")
        self.assertIsNotNone(repeat)
        self.assertIn("confidence", repeat.output_summary)
        self.assertIn("bge-m3", repeat.model_used)
        self.assertIsNotNone(item_match)
        self.assertIn("Maggi Masala 12-pack", item_match.output_summary)
        self.assertIn("confidence", item_match.output_summary)


if __name__ == "__main__":
    unittest.main()
