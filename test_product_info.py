import json
import unittest
from unittest.mock import patch

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

import app.database as db
from app.data.seed_data import CUSTOMERS
from app.main import run_pipeline
from app.models import Catalogue, Customer, Order, OutboundMessage, OrderStatus
from app.pipeline import match, product_info


class ProductInfoTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as session:
            session.add(Catalogue(
                sku="MAG-12PK",
                name="Maggi Masala 12-pack",
                aliases=json.dumps(["Maggi 12", "Maggi"]),
                unit="box",
                price=12,
                unit_price=12,
                stock=40,
                stock_qty=40,
            ))
            session.add(Catalogue(
                sku="MAG-6PK",
                name="Maggi Masala 6-pack",
                aliases=json.dumps(["Maggi 6", "Maggi"]),
                unit="box",
                price=78,
                unit_price=78,
                stock=15,
                stock_qty=15,
            ))
            session.add(Order(id="ORD-PRODUCT"))
            session.add(Order(id="ORD-AMBIG"))
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def test_answers_price_and_stock_from_catalogue(self):
        with Session(self.engine) as session:
            answer = product_info.answer_product_question(
                session, "What is the price and stock of Maggi 12?"
            )
        self.assertEqual(
            answer.text,
            "Maggi Masala 12-pack: Rs 12 per box, 40 boxes currently available.",
        )
        self.assertFalse(answer.needs_clarification)

    def test_asks_for_pack_size_when_product_is_ambiguous(self):
        with Session(self.engine) as session:
            answer = product_info.answer_product_question(
                session, "Is Maggi in stock?"
            )
        self.assertEqual(answer.text, "Which product and pack size should I check?")
        self.assertTrue(answer.needs_clarification)

    def test_non_product_question_is_not_intercepted(self):
        with Session(self.engine) as session:
            answer = product_info.answer_product_question(
                session, "Good morning"
            )
        self.assertIsNone(answer)

    def test_pipeline_saves_guarded_product_answer_without_ordering(self):
        with patch.object(db, "engine", self.engine):
            run_pipeline(
                "ORD-PRODUCT",
                "text",
                "What is the price of Maggi 12?",
                file_path=None,
            )

        with Session(self.engine) as session:
            order = session.get(Order, "ORD-PRODUCT")
            outbound = session.exec(
                select(OutboundMessage).where(
                    OutboundMessage.order_id == "ORD-PRODUCT"
                )
            ).first()

        self.assertEqual(order.status, OrderStatus.completed)
        self.assertEqual(order.decision, "ANSWERED")
        self.assertIsNotNone(outbound)
        self.assertIn("Rs 12 per box", outbound.text)
        self.assertEqual(outbound.guard_verdict, "pass")
        self.assertFalse(outbound.commits_money)

    def test_pipeline_keeps_ambiguous_product_question_in_asking_state(self):
        with patch.object(db, "engine", self.engine):
            run_pipeline(
                "ORD-AMBIG",
                "text",
                "Is Maggi in stock?",
                file_path=None,
            )

        with Session(self.engine) as session:
            order = session.get(Order, "ORD-AMBIG")
            outbound = session.exec(
                select(OutboundMessage).where(
                    OutboundMessage.order_id == "ORD-AMBIG"
                )
            ).first()

        self.assertEqual(order.status, OrderStatus.asking)
        self.assertEqual(order.decision, "ASK")
        self.assertIn("pack size", outbound.text)

    def test_seeded_demo_buyer_names_match_at_existing_threshold(self):
        expected = {
            "Sharma ji": "C-001",
            "Sharma ji kirana": "C-001",
            "Gupta General Store": "C-002",
            "Verma Stores": "C-003",
            "Patel Super Bazaar": "C-004",
        }
        with Session(self.engine) as session:
            for row in CUSTOMERS:
                customer_id, name, aliases = row[:3]
                customer = session.get(Customer, customer_id)
                if customer is None:
                    customer = Customer(id=customer_id, name=name)
                customer.name = name
                customer.aliases = json.dumps(aliases)
                session.add(customer)
            session.commit()

            for raw_name, customer_id in expected.items():
                with self.subTest(raw_name=raw_name):
                    result = match.match_buyer(session, raw_name)
                    self.assertEqual(result.status, "matched")
                    self.assertEqual(result.best.sku, customer_id)
                    self.assertGreaterEqual(result.confidence, 0.80)


if __name__ == "__main__":
    unittest.main()
