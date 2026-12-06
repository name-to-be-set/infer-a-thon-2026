"""Focused coverage for the stock-report simulator."""

import unittest

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from app.models import AuditEntry, Catalogue, StockEvent
from app.services.stock_assistant import process_stock_report
from app.sie_client import CallResult, SIEGateway


class OfflineGateway:
    live = False


class MediaGateway:
    live = True

    def transcribe_audio_bytes(self, audio, audio_format):
        return CallResult(
            {"transcript": "two Maggi Masala 12-pack boxes spoiled"},
            "fake-speech",
            1,
            0.0,
            False,
        )

    def ocr_image_bytes(self, image):
        return CallResult(
            {"text": "Maggi Masala 12-pack product label"},
            "fake-ocr",
            1,
            0.0,
            False,
        )

    def extract_stock_report(self, text):
        return CallResult(
            {
                "product_query": "Maggi Masala 12-pack",
                "quantity": 2,
                "action": "remove",
                "reason": "spoiled",
                "supplier": "",
                "confidence": 0.98,
            },
            "fake-extractor",
            1,
            0.0,
            False,
        )


class FakeSdk:
    def __init__(self):
        self.calls = []

    def extract(self, model, item, **kwargs):
        self.calls.append((model, item, kwargs))
        if "audio" in item:
            data = {"transcript": "voice report"}
        elif "images" in item:
            data = {"text": "image label"}
        else:
            data = {
                "product_query": "Maggi",
                "quantity": 1,
                "action": "restock",
                "reason": "received",
                "supplier": "",
                "confidence": 0.99,
            }
        return {"data": data}


class StockAssistantTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as session:
            session.add(
                Catalogue(
                    id=1,
                    sku="MAG-12PK",
                    name="Maggi Masala 12-pack",
                    aliases='["Maggi"]',
                    unit="box",
                    price=12,
                    unit_price=12,
                    stock=10,
                    stock_qty=10,
                    low_stock_threshold=2,
                )
            )
            session.add(
                Catalogue(
                    id=2,
                    sku="SURF-1KG",
                    name="Surf Excel 1kg",
                    aliases='["Surf"]',
                    unit="unit",
                    price=99,
                    unit_price=99,
                    stock=20,
                    stock_qty=20,
                    low_stock_threshold=5,
                )
            )
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def _stock(self, session, sku="MAG-12PK"):
        return session.get(Catalogue, sku).stock

    def test_clear_restock_adds_stock_and_audits_report(self):
        with Session(self.engine) as session:
            result = process_stock_report(
                session,
                text="Received 3 Maggi Masala 12-pack",
                gateway=OfflineGateway(),
            )
            event = session.exec(select(StockEvent)).one()
            audit = session.exec(
                select(AuditEntry).where(AuditEntry.step == "stock_assistant")
            ).one()
            stock = self._stock(session)

        self.assertEqual(result["action"], "restock")
        self.assertEqual(stock, 13)
        self.assertEqual(event.quantity_change, 3)
        self.assertEqual(event.created_by, "whatsapp_simulator")
        self.assertIsNotNone(audit)

    def test_clear_spoilage_removes_reported_quantity(self):
        with Session(self.engine) as session:
            result = process_stock_report(
                session,
                text="3 Maggi Masala 12-pack boxes are rotten",
                gateway=OfflineGateway(),
            )
            event = session.exec(select(StockEvent)).one()
            stock = self._stock(session)

        self.assertEqual(result["action"], "remove")
        self.assertEqual(stock, 7)
        self.assertEqual(event.quantity_change, -3)

    def test_ambiguous_and_unknown_reports_do_not_change_stock(self):
        with Session(self.engine) as session:
            for report in (
                "Maggi 3",
                "Received 3 mystery product",
                "Received 3 Maggi and 2 Surf",
                "Not delivered: 3 Maggi Masala 12-pack",
            ):
                with self.subTest(report=report):
                    with self.assertRaises(ValueError):
                        process_stock_report(
                            session, text=report, gateway=OfflineGateway()
                        )
                    self.assertEqual(self._stock(session), 10)
            self.assertEqual(session.exec(select(StockEvent)).all(), [])

    def test_loss_larger_than_current_stock_is_rejected(self):
        with Session(self.engine) as session:
            with self.assertRaisesRegex(ValueError, "exceeds"):
                process_stock_report(
                    session,
                    text="11 Maggi Masala 12-pack are damaged",
                    gateway=OfflineGateway(),
                )

            self.assertEqual(self._stock(session), 10)
            self.assertEqual(session.exec(select(StockEvent)).all(), [])

    def test_voice_and_image_are_combined_before_applying_report(self):
        with Session(self.engine) as session:
            result = process_stock_report(
                session,
                audio=b"voice bytes",
                audio_format="wav",
                image=b"image bytes",
                gateway=MediaGateway(),
            )

            self.assertEqual(self._stock(session), 8)

        self.assertEqual(result["action"], "remove")
        self.assertEqual(result["transcript"], "two Maggi Masala 12-pack boxes spoiled")
        self.assertIn("product label", result["image_text"])

    def test_media_without_sie_is_rejected_without_stock_change(self):
        with Session(self.engine) as session:
            with self.assertRaisesRegex(RuntimeError, "SIE_API_KEY"):
                process_stock_report(
                    session,
                    audio=b"voice bytes",
                    audio_format="wav",
                    gateway=OfflineGateway(),
                )

            self.assertEqual(self._stock(session), 10)
            self.assertEqual(session.exec(select(StockEvent)).all(), [])

    def test_sie_gateway_uses_structured_text_audio_and_image_extraction(self):
        gateway = SIEGateway.__new__(SIEGateway)
        gateway.sdk = FakeSdk()

        report = gateway.extract_stock_report("Received one Maggi")
        transcript = gateway.transcribe_audio_bytes(b"voice", "wav")
        image_text = gateway.ocr_image_bytes(b"image")

        self.assertEqual(report.data["action"], "restock")
        self.assertEqual(transcript.data["transcript"], "voice report")
        self.assertEqual(image_text.data["text"], "image label")
        self.assertEqual(len(gateway.sdk.calls), 3)


if __name__ == "__main__":
    unittest.main()
