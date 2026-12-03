# WhatsApp Order Desk Agent
### Infer-a-thon 2026 · Track 1: Agentic Businesses in India

---

**Workflow:** A wholesale distributor's order desk — the agent reads WhatsApp messages (text, voice, photo, PDF), extracts structured order data, matches items to real catalogue SKUs with confidence scores, checks stock and buyer credit, and either accepts, partially fills, holds for approval, or asks for clarification.

**Input:** Hinglish text, voice notes (Hindi/English), photos of handwritten lists, PDF purchase orders, and payment export files for credit history.

**Action:** Structured order JSON (items, quantities, prices, decision status), a reply composed in the buyer's language, guard-checked before delivery, with human approval required for any money-committing action.

**Proof:** 5 demo cases covering all input formats and edge cases; confidence score on every item match; held-back HOLD case showing credit rule with exact numbers; full audit log with per-step latency and SIE model cost.

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Create .env (copy the example, then add your SIE_API_KEY)
copy .env.example .env

# 3. Seed the database
python seed.py

# 4. Start backend (in one terminal)
uvicorn app.main:app --reload

# 5. Start frontend (in another terminal)
streamlit run frontend/streamlit_app.py
```

Then open **http://localhost:8501** in your browser.

> Without a SIE API key, the app runs in **MOCK mode** — all pipeline steps work with simulated AI output so you can test the full flow end to end.
>
> The Superlinked key must stay in `.env` (gitignored). `.env.example` contains only a placeholder. Run `python test_api_key.py` to verify a real key with an actual embed + rerank call. If a key was ever committed or pushed, regenerate it in the Superlinked console and replace it in `.env`.

---

## Features Beyond the Spec

| Feature | Description |
|---------|-------------|
| Order Status Tracking | Order-desk lifecycle statuses plus pipeline and approval states, with `cancelled` recording exact reason + who cancelled |
| Stock Event System | Every stock change (restock, reserve, sell, adjust) is an immutable log entry |
| Restock Alert | On restock, system scans partial orders and surfaces fillable ones to the owner |
| Due Record | Per-customer credit used vs available, overdue invoice tracking with a 45-day hold rule |
| Mock Mode | Full pipeline runs without an API key — deterministic AI mocks for every step |
| Config Endpoint | All thresholds and rules visible at `/config` and on the dashboard |

---

## Architecture

```
WhatsApp/Upload → [Ingest] → [Read] → [Understand] → [Extract] → [Match] → [Decide] → [Reply] → [Guard] → [Approval Queue] → Output
                              STT/OCR/PDF  lang+intent  GLiNER      bge-m3+Qwen3    Python rules  Qwen gen  Granite guard
```

## Stack

- **Backend:** Python 3.12, FastAPI, SQLModel, SQLite
- **AI Gateway:** SIE Serverless (`sie_client.py` wraps all calls)
- **Frontend:** Streamlit
- **Models:** BAAI/bge-m3, Qwen3-Reranker, lightonocr, docling, gliner2, parakeet-tdt, granite-guardian-2b

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/webhook/message` | Receive a buyer message, start pipeline |
| GET | `/orders` | List all orders |
| GET | `/orders/{id}` | Full order detail + audit trail |
| POST | `/orders/{id}/approve` | Approve / reject / complete |
| GET | `/approvals` | Pending approval queue |
| GET | `/stock` | Full stock status |
| POST | `/stock/{sku}/restock` | Add stock, trigger partial order alerts |
| GET | `/customers` | Customer list with credit/due status |
| GET | `/audit` | Full audit log |
| GET | `/config` | All thresholds and model names |

---

*Never commit your `.env` file. It is in `.gitignore`.*
