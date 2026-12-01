"""Generate a small project summary PDF: PROJECT_SUMMARY.pdf"""
from fpdf import FPDF

pdf = FPDF()
pdf.set_auto_page_break(auto=True, margin=15)

# ---------- Page 1: Overview ----------
pdf.add_page()
pdf.set_font("Helvetica", "B", 20)
pdf.cell(0, 10, "WhatsApp Order Desk Agent", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", "", 11)
pdf.cell(0, 6, "Infer-a-thon 2026 - Track 1: Agentic Businesses in India", new_x="LMARGIN", new_y="NEXT")
pdf.ln(4)

pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "What it is", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", "", 10)
txt = ("An AI agent for a small Indian wholesale distributor that reads WhatsApp orders "
       "(text, voice note, photo of a handwritten list, PDF purchase order), extracts a "
       "structured order, matches messy product names to real catalogue SKUs with a "
       "confidence score, checks stock and the buyer's credit, and replies in the "
       "buyer's language. Any order that commits money waits for human approval.")
pdf.multi_cell(0, 5, txt)
pdf.ln(3)

pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "Stack", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", "", 10)
pdf.multi_cell(0, 5,
    "Backend:   Python 3.12+ / FastAPI / SQLModel / SQLite\n"
    "AI gateway: SIE Serverless (single API key, serverless models) via one wrapper "
    "(sie_client.py) with retries, caching and per-call latency + cost logging\n"
    "Frontend:  Streamlit dashboard (7 screens)\n"
    "Mock mode: runs the full pipeline without an API key (deterministic simulated AI)")
pdf.ln(3)

pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "Pipeline (one message in, one decision out)", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Courier", "", 8.5)
pipeline = (
    "  1 INGEST      detect type: text | voice | image | pdf\n"
    "  2 READ        voice->speech-to-text  image->OCR  pdf->markdown\n"
    "  3 UNDERSTAND  language + intent (order / change / payment / query)\n"
    "  4 EXTRACT     buyer, items, qty, unit, date -> typed JSON\n"
    "  5 MATCH       embed -> top-k -> rerank -> confidence score\n"
    "  6 DECIDE      rules: stock, credit, overdue, min order (pure Python)\n"
    "  7 REPLY       composed in buyer's language\n"
    "  8 GUARD       safety check on outgoing text\n"
    "  9 APPROVE     human queue for anything committing money\n"
    " 10 OUTPUT      order JSON + message JSON + audit log"
)
pdf.multi_cell(0, 4, pipeline)
pdf.ln(3)

pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "Never guess silently - confidence policy", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", "", 10)
pdf.multi_cell(0, 5,
    "Item match score >= 0.80 and gap to 2nd place >= 0.10  ->  accept silently\n"
    "Score 0.50-0.80, or small gap  ->  ASK the buyer (shows top alternatives)\n"
    "Score < 0.50  ->  NO MATCH, never auto-picked\n"
    "OCR / transcript confidence < 0.70  ->  flagged for human check")
pdf.ln(3)

pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "SIE models used", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", "", 10)
pdf.multi_cell(0, 5,
    "bge-m3 (embeddings) - Qwen3 Reranker (confidence) - lightonocr (OCR) -\n"
    "docling (PDF) - gliner2 (entity extraction) - parakeet-tdt (speech) -\n"
    "granite-guardian-2b (guard) - Qwen2.5-7B (reply generation)")

# ---------- Page 2: Features + Run ----------
pdf.add_page()
pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "Beyond the base spec", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", "", 10)
pdf.multi_cell(0, 5,
    "1. Order status tracking - 13 states from 'received' to 'completed'.\n"
    "   Cancelled orders record the exact reason (stock_unavailable, buyer_request,\n"
    "   credit_blocked, duplicate, no_response) plus who cancelled and when.\n"
    "2. Stock event system - every change (restock, reserved, released, sold,\n"
    "   adjustment, low_stock_alert) is an immutable log entry with full history.\n"
    "3. Restock alert - on restock, the system scans partial orders and surfaces\n"
    "   the ones that can now be filled, with one-click approval.\n"
    "4. Due record - per-customer credit used vs available, overdue invoices,\n"
    "   30-day rule firing HOLD with exact numbers in the reason.\n"
    "5. Eval harness - 15 labelled messy messages; reports match / extraction /\n"
    "   decision accuracy and ASK/HOLD correctness, with vs without reranker.")
pdf.ln(3)

pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "Dashboard screens (http://localhost:8501)", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Helvetica", "", 10)
pdf.multi_cell(0, 5,
    "Inbox / Simulator  - send text, voice, image, PDF as a buyer; live pipeline view\n"
    "Order Tracker      - all orders, colour-coded status badges, filters\n"
    "Approval Queue     - approve / reject / complete with one click\n"
    "Stock Manager      - live stock, restock form, event history, low-stock alerts\n"
    "Payments & Dues    - customer ledger, overdue alerts, credit donut chart\n"
    "Audit Log          - every step, model used, latency, estimated cost\n"
    "Config & Metrics   - thresholds, model map, eval run, decision distribution")
pdf.ln(3)

pdf.set_font("Helvetica", "B", 12)
pdf.cell(0, 8, "How to run", new_x="LMARGIN", new_y="NEXT")
pdf.set_font("Courier", "", 9)
pdf.multi_cell(0, 4.5,
    "pip install -r requirements.txt\n"
    "copy .env.example .env    (add SIE_API_KEY to go live)\n\n"
    "python -m uvicorn app.main:app --reload --port 8000\n"
    "python -m streamlit run frontend/streamlit_app.py")
pdf.ln(2)
pdf.set_font("Helvetica", "I", 9)
pdf.multi_cell(0, 4.5,
    "Without an API key the app runs in MOCK mode: the entire pipeline works with "
    "simulated AI output, so the full flow can be tested end to end. API docs at "
    "http://localhost:8000/docs. Seeded data: 25 SKUs, 10 buyers (2 overdue), 5 payments.")

pdf.output("PROJECT_SUMMARY.pdf")
print("PDF written")
