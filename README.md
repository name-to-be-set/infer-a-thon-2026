# OrderDesk AI — WhatsApp Order Desk

Infer-a-thon 2026 · Track 1: Agentic Businesses in India

A WhatsApp order desk for a small Indian wholesale distributor. Kirana shop owners
send orders as messy text/voice notes (Hinglish, Bengali-English mix), and the
agent reads them, matches items to the real catalogue, checks stock and credit,
computes a real delivery plan from actual stock, handles payment/khata splits,
and replies — every number in every reply comes from the database, never hard-coded.
Anything that commits money waits for the shopkeeper's approval first.

## Live link (Render) — https:/agent-6b15579dec47bba56ac--animated-fudge-50b021.netlify.app/

Deploy with the Render Blueprint (`render.yaml`) — it creates `orderdesk-api`
(FastAPI) and `orderdesk-dashboard` (Streamlit) in one click. Render assigns the
exact URLs after you Apply the blueprint (free tier hostnames look like
`https://<name>-xw52.onrender.com`).


See the **Deploy on Render** section below for the steps. `SIE_API_KEY` and
`API_BASE_URL` must be set as Render environment variables — never committed.

## What the product does

| Capability | How it works |
|---|---|
| Ingest | Receives buyer messages (text, voice, image, PDF) via webhook; duplicate messages within 2h are rejected |
| Read | Voice → transcript (OpenAI transcription when configured, otherwise mock), image → OCR, PDF → markdown (mock until wired) |
| Product questions | Answers catalogue price and stock questions from current product records; asks for a pack size when the match is ambiguous |
| Understand | Language detection (Bengali/Hindi/English/Hinglish) + intent (order, change, question, greeting) |
| Extract | Buyer, items, quantities, units, delivery date via Superlinked GLiNER + heuristic fallback |
| Match | Items and buyers matched to catalogue/customer records with Superlinked embed (bge-m3) + rerank (Qwen3), with confidence scores |
| Decide | Hard Python rules: stock availability, credit limit, 45-day overdue invoices, minimum order value, large-order gate → ACCEPT / PARTIAL / HOLD / ASK |
| Reply | Message composed in the buyer's language from verified DB facts; LLM only phrases, never computes; numbers validated against DB |
| Guard | Every outgoing message checked (Granite Guardian); blocked messages replaced with a neutral, number-free reply |
| Approve | Shopkeeper queue: approve / approve khata / reject / complete. Delivery request is created ONLY after the payment/khata gate passes |
| Deliver | Delivery request with partner + status timeline (requested → picked up → delivered) |
| Payments | Customer UPI ID and transaction reference are captured on a simulated payment; it stays pending/unverified until the provider webhook confirms; duplicates are blocked |
| Customer bill | Accepted/partial orders produce an itemized bill in the inbox simulator, with order ID and amount prefilled; a PDF can be downloaded |
| Khata ledger | Per-customer outstanding, overdue days, available credit; payment reminders composed from DB figures |
| Stock assistant | Stock Manager simulator accepts text, voice, or product-label photos; clear received/damaged/spoiled/expired reports are applied to stock, while ambiguous reports are rejected without changes |
| Reports | Daily summary (orders, money received, khata outstanding, low stock) + full audit log with per-step latency and SIE cost |

## Stack

- **Backend:** Python 3.12, FastAPI, SQLModel, SQLite (`orders.db`)
- **Frontend:** Streamlit dashboard (`frontend/streamlit_app.py`)
- **UI theme:** Theme-specific Google Stitch exports for the inbox and
  configuration views; live order, payment, stock, summary, approval, ledger,
  and audit views are rendered by Streamlit with light/dark dashboard CSS
- **AI gateway:** Superlinked (SIE) Serverless, wrapped in `app/sie_client.py` — every AI call goes through this one file
- **Deploy:** Render Blueprint (`render.yaml`) — API + dashboard in one click

## How the dashboard UI is built

The inbox simulator and configuration page use Google Stitch HTML exports for
the selected light or dark theme.
Order, approval, stock, payment, summary, khata, and audit pages load live API
data in Streamlit instead of showing the exports' sample transactions.
Navigation is handled by a single Streamlit sidebar.

Each browser session gets a generated session ID. Order, payment, approval,
summary, khata, and audit queries are scoped to that ID; existing database
records are preserved but do not appear in a new browser session. Catalogue
products and stock remain shared.

**Where the files live.** The Stitch exports are **tracked in this repo** under
`themes/<theme>/`. Locally, `render_stitch_page()` searches the selected theme,
in order:

1. `../../themes/<theme>` (workspace root — preferred when present, so edits
   re-exported from Stitch show up locally without a copy step)
2. `themes/<theme>` — **the tracked copy** (this is what Render uses)
3. `frontend/stitch/<theme>` — alternative vendored location

If none exist it shows an error listing every path it tried instead of failing
silently.

> **After re-exporting the inbox or configuration page, sync its light and dark
> copies** or Render will keep serving the old one:
>
> ```powershell
> # from the repo root (whatsapp-order-desk/)
> Copy-Item "..\..\themes\light\daily_simulator.html" "themes\light\daily_simulator.html" -Force
> Copy-Item "..\..\themes\light\configure.html" "themes\light\configure.html" -Force
> Copy-Item "..\..\themes\dark\daily_simulator.html" "themes\dark\daily_simulator.html" -Force
> Copy-Item "..\..\themes\dark\configure.html" "themes\dark\configure.html" -Force
> ```

**CSS ownership — one rule lives in one file.** These are already defined by
`frontend/light.css` and `frontend/dark.css`, so they must **not** be repeated in
`streamlit_app.py` (duplicate `!important` rules fight each other):

```css
.block-container { padding: 0 !important; max-width: none !important; width: 100% !important; }
#MainMenu, footer, .stDeployButton { visibility: hidden !important; }
```

`streamlit_app.py` adds the **iframe-specific** rules: fit the frame to the
available viewport, override Streamlit's `flex: 0 0 900px` container pin, and
collapse the empty style-injection blocks. The Streamlit header remains visible
so its sidebar toggle continues to work.

**Rules for editing the Stitch files:** never rewrite the `<head>`, `<link>`,
Tailwind `<script>` or `<style>` blocks, and never build them as Python
f-strings — the `{ }` inside CSS and the Tailwind config break `.format()`.
Read them with `path.read_text(encoding="utf-8")`.

> **Known limitation:** 6 illustration `<img>` tags point at
> `lh3.googleusercontent.com/aida/…` URLs that now redirect to Google sign-in, so
> those images render broken. This reproduces when opening the raw file via
> `file://` — it is a defect in the export, not in the embedding.

## Simple workflow

**Buyer side (what the pipeline does with one message):**

```
buyer sends WhatsApp text/voice/image/PDF
   → ingest (dedupe within 2h) → read (STT/OCR/PDF)
   → understand (language + intent) → extract (buyer/items/qty/date)
   → match (bge-m3 embed + Qwen3 rerank, confidence scores)
   → decide (stock | credit | overdue | min order → ACCEPT/PARTIAL/HOLD/ASK)
   → reply in the buyer's language, every number taken from the DB
   → guard (safety check) → send reply
```

**Shopkeeper side (the order you actually work the desk):**

```
Inbox / Simulator  →  Approval Queue  →  Order Tracker  →  Payments & Dues
        ↑                                                            │
        └──────────────  Stock Manager  ←─────────────────────────────┘
                    Khata Ledger · Daily Summary · Audit Log · Config & Metrics
```

Two gates matter most:

- **Approval Queue before money moves** — approve / approve khata / reject /
  complete. Nothing that commits money happens before this.
- **Payment webhook before payment counts** — a chat-side payment stays
  `UNVERIFIED` until the provider hits `/webhook/payment`.

Page-by-page detail is in [Dashboard pages](#dashboard-pages).

## How to run (3 commands)

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure + seed the database
copy .env.example .env
# (optional) add your SIE_API_KEY to .env — the app runs fully in MOCK mode without it
python seed.py

# 3. Run the backend and the dashboard
python -m uvicorn app.main:app --reload --port 8000
# in a second terminal — use `python -m streamlit`: the bare `streamlit`
# executable is often not on PATH, which makes the command below fail
python -m streamlit run frontend/streamlit_app.py --server.port 8501
# Open http://localhost:8501
```

On Windows you can also double-click `start_backend.bat` and `start_frontend.bat` (or run `setup.bat` first time).

Start the backend first so dashboard data and actions can reach the API. Quick
health check:

```bash
curl http://127.0.0.1:8000/config     # backend up
curl http://127.0.0.1:8501/_stcore/health   # dashboard up
```

Without API keys the app runs in deterministic **MOCK mode** for the order pipeline,
so the full flow is testable offline. Configure `SIE_API_KEY` and/or
`OPENAI_API_KEY` in `.env` (gitignored) to enable the corresponding live services.

The Stock Manager text simulator can work offline when the report contains an
exact catalogue name/SKU, one quantity, and an explicit stock action. Voice and
image reports require `SIE_API_KEY`; processing failures and unclear reports do
not apply a stock change. The simulator does not send messages to a real WhatsApp
account.

The inbox also supports browser voice recording and reading replies aloud. To
transcribe recorded audio instead of using the demo transcript, set
`OPENAI_API_KEY` in `.env`; recorded audio is then sent to OpenAI's transcription
API. Without that key, voice reading remains in MOCK mode. Image OCR and PDF
reading also remain mocked until their model routes are configured.

## The pipeline

```
[1 INGEST]   type detect + duplicate check
   │
[2 READ]     voice→STT  image→OCR  pdf→markdown  (text passes through)
   │
[3 UNDERSTAND] language + intent detection
   │
[4 EXTRACT]  buyer / items / qty / unit / date  (GLiNER + fallback parser)
   │
[5 MATCH]    buyer + items → SKUs  (bge-m3 embed + Qwen3 rerank, confidence scores)
   │
[6 DECIDE]   Python rules: stock | credit | 45-day overdue | min order | large order
   │          ACCEPT / PARTIAL / HOLD / ASK
   │
[7 REPLY]    buyer-language message from verified DB facts (Qwen generate, validated fallback)
   │
[8 GUARD]    Granite Guardian safety check on every outgoing message
   │
[9 APPROVE]  shopkeeper queue — required before anything commits money
   │
[10 OUTPUT]  order JSON + reply JSON + audit log + delivery request
```

## SIMULATED vs REAL (honest limits)

| Part | Status in this repo | Real version (production) |
|---|---|---|
| Chat | **Simulated** — dashboard inbox sends text, recorded voice, image, PDF, or audio attachments; browser speech playback is available for replies | WhatsApp Business API webhook at `/webhook/message` |
| Payments | **Simulated** — the "send payment" box saves an UNVERIFIED attempt; a screenshot is never proof. Trusted only when the provider calls `/webhook/payment` | Razorpay / UPI gateway webhook; payment link generated per order by the provider |
| Payment link | Not generated here | Per-order Razorpay payment link sent to the customer |
| Delivery partner | Simulated status timeline; shopkeeper advances stages in the dashboard | Courier partner API / delivery webhooks |
| Database | SQLite file (ephemeral on Render free tier; re-seeds on boot) | Hosted Postgres (`DATABASE_URL`) |

**Money safety:** chat-side payments can never auto-approve. Only a provider webhook
verifies money; duplicate UPI references are rejected and the shopkeeper is alerted.
A delivery request is never created before the approval/payment gate passes
(see `app/services/approval.py` — covered by `test_approval_delivery.py`).

## Where Superlinked (SIE) is used

Superlinked is the AI gateway for the whole app — one client (`sie_client.py`), every AI call
goes through it, live mode when `SIE_API_KEY` is set, deterministic mock mode otherwise:

- **[5 MATCH]** Item & buyer matching: `encode` → BAAI/bge-m3 embeddings (semantic, typo-tolerant:
  "magi" matches "Maggi") + `rerank` → Qwen3 cross-encoder confidence. Combined score drives
  matched / ask / no_match decisions, all written to the audit log.
- **[4 EXTRACT]** `extract_entities` → urchade/gliner_multi-v2.1 zero-shot NER for buyer,
  item, quantity, unit, date, price. Falls back to the heuristic parser if SIE is unavailable.
- **[7 REPLY]** `generate` → Qwen/Qwen3-4B-Instruct-2507 phrases the customer message using a
  verified structured context; any invented number is discarded in favour of the DB fallback.
- **[8 GUARD]** `guard` → Granite Guardian-style safety check on every outgoing message
  (heuristic mock until the Serverless guard route is wired).
- **Stock assistant** uses SIE structured extraction for stock reports,
  Parakeet for voice transcription, and LightOnOCR for image text. These calls
  fail explicitly instead of substituting demo/mock content before an inventory
  change.
- **[2 READ]** OpenAI Whisper transcription is available when `OPENAI_API_KEY` is configured;
  OCR (lightonocr) and PDF (docling) remain mock until their Serverless routes are wired.
  Transcription failures log a warning and fall back to mock.

## Dashboard pages

1. **Inbox / Simulator** — send buyer messages, watch the 8-step pipeline live, simulate payments, fire the mock gateway webhook
2. **Order Tracker** — all orders with status, items, match scores, invoice PDF download, delivery timeline
3. **Daily Summary** — today's orders, money received, khata outstanding, low stock
4. **Khata Ledger** — per-customer balances, overdue alerts, payment history, reminders
5. **Approval Queue** — approve / approve khata / reject / complete; blocked orders shown with reasons
6. **Stock Manager** — live stock, text/voice/image report simulator, low-stock → recommended distributor, restock orders, event history
7. **Payments & Dues** — customer ledger, pending (unverified) payment attempts, shopkeeper alerts
8. **Audit Log** — every pipeline step with latency, model, cost; filterable by order/step
9. **Config & Metrics** — all thresholds, model names, SIE live/mock mode, eval accuracy table

## Key API endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/webhook/message` | Receive a buyer message; starts the pipeline |
| POST | `/webhook/payment` | Provider webhook — the only trusted payment confirmation |
| POST | `/payments/simulate` | Chat-side (simulated) payment attempt — unverified |
| GET | `/orders` / `/orders/{id}` | Orders and full order detail with audit trail |
| POST | `/orders/{id}/approve` | Shopkeeper approve / approve khata / reject / complete |
| GET | `/approvals` | Pending approval queue |
| GET | `/stock` | Stock status with low/critical flags |
| POST | `/stock/assistant/report` | Process one simulator stock report; applies only clear, confidently matched changes |
| GET | `/customers` | Customer list with credit and khata status |
| GET | `/api/daily-summary` | Today's business snapshot |
| GET | `/api/invoice/{id}` | Invoice/chalan PDF — all figures from DB |
| GET | `/audit` | Full audit log |
| GET | `/config` | Thresholds, rules, models, SIE mode |

## Tests

```bash
python -m unittest test_pipeline test_approval_delivery test_payment_verification test_reply_guard test_sie_matching test_distributor test_invoice test_api_key test_integration test_product_info test_voice_transcription
```

The tests cover: messy multilingual orders, match/ask/no-match, seeded demo buyer names,
catalogue-backed product answers, voice transcription parsing, duplicate payment blocking,
the approval gate (no delivery before payment/khata passes), credit-limit holds, guarded replies,
invoice PDF figures, and the SIE match pipeline.

## Deploy on Render

1. Push this repo to GitHub. Confirm `.env` and `orders.db` were NOT pushed (both in `.gitignore`);
   `.env.example` contains only placeholder values — no real keys in the repo.
2. Render dashboard → **New → Blueprint** → pick the repository → **Apply**.
   `render.yaml` creates `orderdesk-api` (FastAPI) and `orderdesk-dashboard` (Streamlit).
3. In the `orderdesk-api` service **Environment**, add `SIE_API_KEY` (from console.superlinked.com).
   Save; the service redeploys automatically.
4. In the `orderdesk-dashboard` service **Environment**, set `API_BASE_URL` to the backend's
   Render URL (the `render.yaml` value is an example).
5. Open the dashboard URL. Cold start on free tier: refresh once if the backend is asleep.

## Definition of Done

- [x] Three order sizes give three different replies (verified: Rs 240 / Rs 297 / Rs 4,200)
- [x] Delivery request is never created before the approval rule passes (`test_approval_delivery.py`)
- [x] Payment, khata and delivery all visible in the dashboard
- [x] Duplicate payment is blocked (`test_payment_verification.py`)
- [x] README explains simulator vs real
- [x] `.env` in `.gitignore`, no keys in the repo
- [ ] Live link works on Render — requires the manual deploy steps above
- [ ] Short demo video / pitch — see `DEMO.md` for the 2-3 minute script

## Honest limits

- No real WhatsApp Business API or Razorpay credentials are included; both are simulated until
  you wire the webhooks and add provider keys to Render environment variables.
- SQLite on Render's free tier is ephemeral: the database re-seeds on every boot, so demo data
  is always present but real orders are lost on restart. Point `DATABASE_URL` at hosted Postgres
  for persistence.
- Guard/reply generation use deterministic mocks without a SIE key; behaviour is identical in
  structure, only the model source changes.

---

*Never commit `.env`. If a key was ever pushed, regenerate it in the Superlinked console and
replace it in `.env` everywhere.*
