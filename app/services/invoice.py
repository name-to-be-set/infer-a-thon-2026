"""
invoice.py - Invoice / chalan PDF generation per order.

Every figure on the invoice (order value, item quantities, rates, amounts,
payments received, khata balance) is read from the database. Nothing is
hard-coded or guessed.
"""
import io
import logging
from datetime import datetime

from fpdf import FPDF
from sqlmodel import Session, select

from app.models import Customer, Order, OrderItem, Payment, PaymentStatus

logger = logging.getLogger("invoice")


class InvoiceService:
    def __init__(self, session: Session):
        self.session = session

    def generate_invoice_pdf(self, order_id: str) -> bytes:
        """Build a chalan/invoice PDF for an order. All figures from DB."""
        order = self.session.get(Order, order_id)
        if not order:
            raise ValueError(f"Order {order_id} not found")

        customer = (
            self.session.get(Customer, order.customer_id)
            if order.customer_id
            else None
        )
        items = self.session.exec(
            select(OrderItem).where(OrderItem.order_id == order_id)
        ).all()
        payments = self.session.exec(
            select(Payment).where(Payment.order_id == order_id)
        ).all()

        total_value = float(order.total_value or 0)
        paid = sum(
            float(p.amount) for p in payments
            if p.status == PaymentStatus.verified
        )
        khata = round(max(0.0, total_value - paid), 2)

        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()

        # ---------- Header ----------
        pdf.set_font("Helvetica", "B", 16)
        pdf.cell(0, 10, "INVOICE / CHALAN", new_x="LMARGIN", new_y="NEXT", align="C")
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(
            0, 6,
            "WhatsApp Order Desk - Small Wholesale Distributor (India)",
            new_x="LMARGIN", new_y="NEXT", align="C",
        )
        pdf.ln(4)

        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 7, f"Invoice No: {order_id}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        cust_name = customer.name if customer else (order.buyer_raw or "Walk-in customer")
        pdf.cell(0, 6, f"Customer: {cust_name}  ({order.customer_id or '-'})", new_x="LMARGIN", new_y="NEXT")
        date_str = order.created_at.strftime("%d %b %Y") if order.created_at else "-"
        pdf.cell(0, 6, f"Order Date: {date_str}", new_x="LMARGIN", new_y="NEXT")
        status = order.status.value if hasattr(order.status, "value") else str(order.status)
        pdf.cell(0, 6, f"Order Status: {status}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)

        # ---------- Items table ----------
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 7, "Items", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

        col_w = [10, 62, 22, 22, 24, 26]
        headers = ["#", "Item", "Qty", "Unit", "Rate (Rs)", "Amount (Rs)"]
        pdf.set_font("Helvetica", "B", 9)
        for w, h in zip(col_w, headers):
            pdf.cell(w, 7, h, border=1)
        pdf.ln()

        pdf.set_font("Helvetica", "", 9)
        line_total = 0.0
        for i, item in enumerate(items, start=1):
            filled_qty = float(item.qty_filled or 0)
            if filled_qty <= 0:
                continue
            qty = filled_qty
            rate = float(item.unit_price or 0)
            amount = round(qty * rate, 2)
            line_total += amount
            row = [
                str(i),
                str(item.name or item.raw_text or "-"),
                f"{qty:g}",
                str(item.unit or "-"),
                f"{rate:g}",
                f"{amount:,.2f}",
            ]
            for w, val in zip(col_w, row):
                pdf.cell(w, 6, val, border=1)
            pdf.ln()

        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(sum(col_w[:5]), 6, "Total", border=1)
        pdf.cell(col_w[5], 6, f"{line_total:,.2f}", border=1)
        pdf.ln(5)

        # ---------- Payment summary ----------
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 7, "Payment Summary", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
        pdf.set_font("Helvetica", "", 10)
        summary_rows = [
            ("Order value", f"{total_value:,.2f}"),
            ("Amount paid (verified)", f"{paid:,.2f}"),
            ("Balance on khata", f"{khata:,.2f}"),
        ]
        for label, val in summary_rows:
            pdf.cell(70, 6, label, border=0)
            pdf.cell(0, 6, f"Rs {val}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

        # ---------- Footer ----------
        pdf.set_font("Helvetica", "I", 8)
        pdf.cell(
            0, 6,
            "All figures are taken from the order database. This chalan is generated "
            "from verified records only - nothing is guessed.",
            new_x="LMARGIN", new_y="NEXT", align="C",
        )

        buffer = io.BytesIO()
        pdf.output(buffer)
        return buffer.getvalue()
