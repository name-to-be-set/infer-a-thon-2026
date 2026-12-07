import json
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine

from app.models import Catalogue, Customer, Order
from app.main import run_pipeline
from app.pipeline import decide, extract, match, read, understand
from app.pipeline.ingest import detect_type, is_duplicate, make_message_hash


MESSAGES = [
    {
        "text": "Sharma ji, Maggi 12 wala box paanch bhej dena kal",
        "buyer_raw": "Sharma ji",
        "customer_id": "C-001",
        "customer_name": "Sharma ji kirana",
        "sku": "MAG-12PK",
        "qty": 5,
        "date_offset": 1,
        "language": "hi-en",
        "decision": "ASK",
    },
    {
        "text": "Gupta General Store, do darjan Surf Excel 1kg bhej dena parso",
        "buyer_raw": "Gupta General Store",
        "customer_id": "C-002",
        "customer_name": "Gupta General Store",
        "sku": "SURF-1KG",
        "qty": 24,
        "date_offset": 2,
        "language": "hi-en",
        "decision": "PARTIAL",
    },
    {
        "text": "Verma Stores, দুই carton Maggi পাঠান",
        "buyer_raw": "Verma Stores",
        "customer_id": "C-003",
        "customer_name": "Verma Stores",
        "sku": "MAG-12PK",
        "qty": 2,
        "date_offset": 1,
        "language": "bn",
        "decision": "HOLD",
    },
    {
        "text": "Patel Super Bazaar, teen packet Surf Exel 1kg bhej dena kal",
        "buyer_raw": "Patel Super Bazaar",
        "customer_id": "C-004",
        "customer_name": "Patel Super Bazaar",
        "sku": "SURF-1KG",
        "qty": 3,
        "date_offset": 1,
        "language": "hi-en",
        "decision": "ACCEPT",
    },
    {
        "text": "Sharma ji, Magi 12 wla 50 box bhejdo",
        "buyer_raw": "Sharma ji",
        "customer_id": "C-001",
        "customer_name": "Sharma ji kirana",
        "sku": "MAG-12PK",
        "qty": 50,
        "date_offset": 1,
        "language": "hi-en",
        "decision": "PARTIAL",
        "message_type": "voice",
    },
]


class OrderPipelineTests(unittest.TestCase):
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
                    id=1,
                    sku="MAG-12PK",
                    name="Maggi Masala 12-pack",
                    aliases=json.dumps(["Maggi", "Maggi 12", "Maggi 12 wala"]),
                    price=12,
                    unit_price=12,
                    stock=40,
                    stock_qty=40,
                ),
                Catalogue(
                    id=2,
                    sku="SURF-1KG",
                    name="Surf Excel 1kg",
                    aliases=json.dumps(["Surf Excel", "Surf 1kg"]),
                    price=99,
                    unit_price=99,
                    stock=20,
                    stock_qty=20,
                ),
                Customer(
                    id="C-001",
                    name="Sharma ji kirana",
                    aliases=json.dumps(["Sharma General Store"]),
                    credit_limit=20000,
                    outstanding=8500,
                    khata_balance=8500,
                ),
                Customer(
                    id="C-002",
                    name="Gupta General Store",
                    aliases=json.dumps(["Gupta Provision"]),
                    credit_limit=15000,
                    outstanding=3000,
                    khata_balance=3000,
                ),
                Customer(
                    id="C-003",
                    name="Verma Stores",
                    aliases=json.dumps(["Verma Kirana"]),
                    credit_limit=25000,
                    outstanding=18000,
                    khata_balance=18000,
                    overdue_days=45,
                    overdue_amount=8000,
                ),
                Customer(
                    id="C-004",
                    name="Patel Super Bazaar",
                    aliases=json.dumps(["Patel Mart"]),
                    credit_limit=50000,
                    outstanding=12000,
                    khata_balance=12000,
                ),
            ])
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def _run_to_decision(self, message):
        message_type = message.get("message_type", "text")
        if message_type == "voice":
            with patch(
                "app.pipeline.read.read_voice",
                return_value=read.ReadResult(text=message["text"], confidence=0.9),
            ) as voice_reader:
                read_result = read.read_message(
                    message_type,
                    file_path="voice-note.ogg",
                )
                voice_reader.assert_called_once_with("voice-note.ogg")
        else:
            read_result = read.read_message(message_type, content=message["text"])

        understood = understand.understand(read_result.text)
        with patch(
            "app.pipeline.extract.sie.extract_entities",
            return_value=SimpleNamespace(data={"entities": {}}, mock=True),
        ):
            extracted = extract.extract(read_result.text)

        with Session(self.engine) as session:
            expected_product = session.get(Catalogue, message["sku"])
            expected_customer = session.get(Customer, message["customer_id"])

            def rerank(_query, candidates, model=None):
                preferred_name = (
                    expected_customer.name
                    if any(expected_customer.name in candidate for candidate in candidates)
                    else expected_product.name
                )
                scores = [
                    0.99 if preferred_name in candidate else 0.01
                    for candidate in candidates
                ]
                return SimpleNamespace(data={"scores": scores})

            with (
                patch("app.pipeline.match.sie.encode", return_value=SimpleNamespace(data={})),
                patch("app.pipeline.match.sie.rerank", side_effect=rerank),
            ):
                buyer_match = match.match_buyer(session, extracted.buyer_raw or "")
                item_matches = [
                    (item, match.match_item(session, item.text))
                    for item in extracted.items
                ]

            customer_id = (
                buyer_match.best.sku
                if buyer_match.status == "matched" and buyer_match.best
                else None
            )
            matched_items = [
                {
                    "sku": result.best.sku,
                    "name": result.best.name,
                    "qty": item.qty,
                    "unit": item.unit,
                }
                for item, result in item_matches
                if result.status == "matched" and result.best
            ]
            unmatched_items = [
                item.text for item, result in item_matches
                if result.status == "no_match"
            ]
            ask_items = [
                item.text for item, result in item_matches
                if result.status == "ask"
            ]
            decision = decide.decide(
                session=session,
                customer_id=customer_id,
                matched_items=matched_items,
                unmatched_items=unmatched_items,
                ask_items=ask_items,
                buyer_raw=extracted.buyer_raw,
            )
            current_stock = session.get(Catalogue, message["sku"]).stock

        return read_result, understood, extracted, item_matches, decision, current_stock

    def test_five_messy_messages_reach_a_business_decision(self):
        for message in MESSAGES:
            with self.subTest(message=message["text"]):
                read_result, understood, extracted, item_matches, decision, stock = (
                    self._run_to_decision(message)
                )
                self.assertIsInstance(read_result.text, str)
                self.assertEqual(understood.intent, "order")
                self.assertEqual(understood.language, message["language"])
                self.assertEqual(extracted.buyer_raw, message["buyer_raw"])
                self.assertEqual(len(extracted.items), 1)
                self.assertEqual(extracted.items[0].qty, message["qty"])
                self.assertEqual(
                    extracted.requested_date_offset,
                    message["date_offset"],
                )
                self.assertEqual(item_matches[0][1].status, "matched")
                self.assertEqual(decision.status, message["decision"])
                self.assertEqual(stock, 40 if message["sku"] == "MAG-12PK" else 20)

    def test_media_readers_return_plain_text(self):
        self.assertIsInstance(read.read_message("text", content="order"), read.ReadResult)
        self.assertIsInstance(
            read.read_message("voice", file_path="note.ogg").text,
            str,
        )
        self.assertIsInstance(
            read.read_message("image", file_path="order.png").text,
            str,
        )
        self.assertIsInstance(
            read.read_message("pdf", file_path="order.pdf").text,
            str,
        )

    def test_match_reports_matched_ambiguous_and_no_match(self):
        scores_by_call = iter(([0.95, 0.1], [0.8, 0.8], [0.49, 0.1]))
        with Session(self.engine) as session:
            with (
                patch("app.pipeline.match.sie.encode", return_value=SimpleNamespace(data={})),
                patch(
                    "app.pipeline.match.sie.rerank",
                    side_effect=lambda *args, **kwargs: SimpleNamespace(
                        data={"scores": next(scores_by_call)}
                    ),
                ),
            ):
                results = [
                    match.match_item(session, "Maggi"),
                    match.match_item(session, "Maggi"),
                    match.match_item(session, "unknown item"),
                ]
        self.assertEqual(
            [result.status for result in results],
            ["matched", "ask", "no_match"],
        )

    def test_ingest_type_and_two_hour_duplicate_window(self):
        self.assertEqual(detect_type("unknown", "note.OPUS"), "voice")
        self.assertEqual(detect_type("text", "order.pdf"), "pdf")
        self.assertEqual(detect_type("image", None), "image")

        message_hash = make_message_hash("Sharma ji", "Maggi   5")
        self.assertEqual(
            message_hash,
            make_message_hash(" sharma JI ", "maggi 5"),
        )
        now = datetime.now(timezone.utc)
        with Session(self.engine) as session:
            session.add_all([
                Order(
                    id="recent",
                    message_hash=message_hash,
                    created_at=now - timedelta(minutes=119),
                ),
                Order(
                    id="old",
                    message_hash=message_hash,
                    created_at=now - timedelta(minutes=121),
                ),
            ])
            session.commit()
            self.assertTrue(is_duplicate(session, message_hash, now=now))
            self.assertFalse(
                is_duplicate(
                    session,
                    message_hash,
                    now=now + timedelta(minutes=2),
                )
            )

    def test_empty_order_cannot_be_accepted(self):
        with Session(self.engine) as session:
            decision = decide.decide(
                session=session,
                customer_id="C-001",
                matched_items=[],
                unmatched_items=[],
                ask_items=[],
            )
        self.assertEqual(decision.status, "ASK")
        self.assertIn("items", decision.ask_fields)

    def test_tiny_order_is_asked_before_approval(self):
        with Session(self.engine) as session:
            decision = decide.decide(
                session=session,
                customer_id="C-001",
                matched_items=[{"sku": "MAG-12PK", "qty": 1}],
                unmatched_items=[],
                ask_items=[],
            )
        self.assertEqual(decision.status, "ASK")
        self.assertIn("add_items", decision.ask_fields)

    def test_partial_order_value_uses_only_filled_quantity(self):
        with Session(self.engine) as session:
            decision = decide.decide(
                session=session,
                customer_id="C-002",
                matched_items=[{
                    "sku": "SURF-1KG",
                    "name": "Surf Excel 1kg",
                    "qty": 24,
                    "unit": "unit",
                }],
                unmatched_items=[],
                ask_items=[],
            )

        self.assertEqual(decision.status, "PARTIAL")
        self.assertEqual(decision.total_value, 20 * 99)

    def test_litre_package_size_is_not_used_as_requested_quantity(self):
        text = (
            "Hi, please send 10 bags of Tata Salt 1kg and "
            "5 cartons of Fortune Oil 1L."
        )
        with patch(
            "app.pipeline.extract.sie.extract_entities",
            return_value=SimpleNamespace(data={"entities": {}}, mock=True),
        ):
            result = extract.extract(text)

        self.assertEqual(
            [(item.text, item.qty, item.unit) for item in result.items],
            [
                ("Tata Salt 1kg", 10, "bag"),
                ("Fortune Oil 1L", 5, "carton"),
            ],
        )

    def test_questions_and_greetings_are_non_order_intents(self):
        self.assertEqual(understand.detect_intent("What is the Maggi price?"), "question")
        self.assertEqual(understand.detect_intent("Namaste"), "greeting")
        self.assertEqual(
            understand.detect_intent("500 aaj dunga, baki khata me likh do"),
            "question",
        )

    def test_non_order_is_cancelled_and_unclear_order_asks(self):
        cases = [
            ("greeting", "Namaste", "cancelled", "NO_MATCH"),
            ("unclear", "Sharma ji, Maggi chahiye", "asking", "ASK"),
        ]
        with patch("app.database.engine", self.engine), patch(
            "app.pipeline.extract.sie.extract_entities",
            return_value=SimpleNamespace(data={"entities": {}}, mock=True),
        ):
            for order_id, text, expected_status, expected_decision in cases:
                with Session(self.engine) as session:
                    session.add(Order(id=order_id))
                    session.commit()

                run_pipeline(order_id, "text", text, file_path=None)

                with Session(self.engine) as session:
                    order = session.get(Order, order_id)
                    self.assertEqual(order.status, expected_status)
                    self.assertEqual(order.decision, expected_decision)


if __name__ == "__main__":
    unittest.main()
