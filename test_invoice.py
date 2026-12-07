"""Invoice / chalan PDF generation per order — all figures from DB."""

import re
import unittest
import zlib
from datetime import datetime, timezone

from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from app.models import (
    Catalogue,
    Customer,
    Order,
    OrderItem,
    OrderStatus,
    Payment,
    PaymentStatus,
)
from app.services.invoice import InvoiceService


def _pdf_text(data: bytes) -> str:
    """Extract and decompress all PDF content streams to plain text."""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        raw = m.group(1)
        try:
            out.append(zlib.decompress(raw).decode("latin-1", errors="ignore"))
        except Exception:
            pass
    return "".join(out)


class InvoiceTests(unittest.TestCase):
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
                    id=1, sku="RICE-25KG", name="India Gate Basmati 25kg",
                    price=1450, unit_price=1450, stock=6, stock_qty=6,
                ),
                Customer(id="C-001", name="Ramesh Store", credit_limit=5000,
                         outstanding=100, khata_balance=100),
                Order(
                    id="ORD-INV-001", customer_id="C-001",
                    buyer_raw="Ramesh Store", total_value=1450.0, total=1450.0,
                    status=OrderStatus.approved, created_at=now,
                ),
                OrderItem(
                    order_id="ORD-INV-001", raw_text="Rice 25kg 1 bag",
                    sku="RICE-25KG", product_id=1,
                    name="India Gate Basmati 25kg", qty_requested=1, qty=1,
                    qty_filled=1, qty_pending=0, unit="bag", unit_price=1450.0,
                    line_total=1450.0, match_score=0.99, item_status="matched",
                ),
                Payment(
                    customer_id="C-001", order_id="ORD-INV-001", amount=500.0,
                    amount_received=500.0, mode="upi", method="upi",
                    status=PaymentStatus.verified, reference="UPI-INV-1",
                    created_at=now,
                ),
            ])
            session.commit()

    def tearDown(self):
        self.engine.dispose()

    def test_invoice_pdf_contains_only_db_figures(self):
        with Session(self.engine) as session:
            pdf = InvoiceService(session).generate_invoice_pdf("ORD-INV-001")

        text = _pdf_text(pdf)
        self.assertTrue(pdf.startswith(b"%PDF"), "should be a valid PDF")
        self.assertIn("ORD-INV-001", text)
        self.assertIn("Ramesh Store", text)
        self.assertIn("India Gate Basmati 25kg", text)
        # Order value, amount paid, and khata balance all come from the DB.
        self.assertIn("1,450.00", text)
        self.assertIn("500.00", text)
        self.assertIn("950.00", text)

    def test_partial_order_invoice_uses_filled_quantity(self):
        with Session(self.engine) as session:
            item = session.exec(
                select(OrderItem).where(OrderItem.order_id == "ORD-INV-001")
            ).first()
            item.qty_requested = 3
            item.qty_filled = 1
            session.add(item)
            session.add(OrderItem(
                order_id="ORD-INV-001",
                raw_text="Unfilled item",
                sku="UNFILLED",
                name="Unfilled item",
                qty_requested=2,
                qty=2,
                qty_filled=0,
                qty_pending=2,
                unit="unit",
                unit_price=99.0,
                line_total=0.0,
                match_score=0.9,
                item_status="pending",
            ))
            session.commit()
            pdf = InvoiceService(session).generate_invoice_pdf("ORD-INV-001")

        text = _pdf_text(pdf)
        self.assertIn("1,450.00", text)
        self.assertNotIn("4,350.00", text)
        self.assertNotIn("Unfilled item", text)

    def test_invoice_missing_order_raises(self):
        with Session(self.engine) as session:
            with self.assertRaises(ValueError):
                InvoiceService(session).generate_invoice_pdf("ORD-NOPE")


if __name__ == "__main__":
    unittest.main()
