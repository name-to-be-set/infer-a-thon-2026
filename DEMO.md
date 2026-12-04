# Demo Script — OrderDesk AI (2–3 minutes)

**Product:** WhatsApp order desk for a small Indian wholesale distributor
**Demo data:** Seed DB (25 SKUs, 5 customers) — all numbers below come from the database,
never hard-coded.

**Setup before going live:** Open the dashboard at `http://localhost:8501` (or the Render link).
Backend running on port 8000. No SIE key needed — MOCK mode is deterministic and works offline.

---

## 1. Customer sends a messy order in Bengali-English mix (≈30s)

**Inbox / Simulator page.** Send as buyer "Verma Stores":

```
Verma Stores, দুই carton Maggi পাঠানkal aaj hi chahiye
```
("Send 2 cartons of Maggi, need them today")

Click **Send**. Watch the **Pipeline View** on the right step through live:
INGEST → READ → UNDERSTAND (bn, order) → EXTRACT (Maggi 12-pack, 2 cartons, today)
→ MATCH (`'দুই carton Maggi পাঠান' → Maggi Masala 12-pack, confidence 0.99, bge-m3 + Qwen3 rerank`)
→ DECIDE → REPLY → GUARD.

**Expected reply (from DB, live):**
> "Ji Verma Stores, Maggi Masala 12-pack 2 unit (Rs 24); 2 aaj. Total Rs 24. Aap payment kaise karenge?"

Every number — SKU price, quantity, total — comes from the catalogue/order table. The LLM only phrased it; any invented number would have been discarded by the validator.

---

## 2. Agent confirms items, total and a real delivery plan (≈30s)

The reply already contains the **real delivery plan**, computed from actual stock (`FulfillmentService` reads `Catalogue.stock` + `Incoming` supplier deliveries):

> Maggi Masala 12-pack — 2 aaj (from current stock of 40).

Show the **Order Tracker** page: order status `awaiting_approval`, decision `ACCEPT`, match score, item line with `qty_filled = 2`, `unit_price = 12`. The delivery plan was computed from live DB stock — not a template.

---

## 3. Customer: "500 aaj, baki khata." Agent repeats the split (≈30s)

Send a second message as the same buyer:

```
500 aaj dunga, baki khata me likh do
```

The pipeline detects the payment-split intent (khata + amount + aaj) and proposes:
- pay now: Rs 500
- khata: Rs (total − 500)

The split is persisted as a **proposal only** (`Invoice.status = awaiting_confirmation`) — no balance changes, no money committed. The reply repeats the verified split:

> "Ji Verma Stores, Rs 500 aaj aur Rs X khata mein likhen? Please confirm."

Show the dashboard **Payments & Dues** page: pending payment attempt for this order, amount Rs 500, status `pending` — awaiting the provider webhook.

---

## 4. Mock payment webhook fires → payment verified (≈30s)

**Inbox / Simulator → "Mock payment gateway (fire webhook)"**, or hit:
`POST /webhook/payment?order_id=<id>&amount=500&reference=UPI-DEMO&status=success`

The webhook:
- checks the single-use UPI reference (duplicates rejected — see step 7),
- verifies payment, applies it to the ledger: invoice paid Rs 500, khata balance Rs X,
- reduces `customer.outstanding`.

Refresh the order page: `payment_verified`, invoice shows `paid 500 / khata X`.

---

## 5. Order approved → delivery request created → customer notified (≈30s)

**Approval Queue page.** The order waits here (it committed money). Click **✅ APPROVE** as "Owner".

Behind the scenes (`approval.approve`):
- the payment/khata gate runs: verified payment > 0 ✓, remainder covered by approved khata ✓
- stock is deducted (immutable `StockEvent` of type `sold`)
- the held reply is released to the customer
- **a Delivery record is created** with partner "Local Delivery Partner", status `requested` — and only now.

Show the order detail: delivery partner + timeline starts at Requested. The customer is notified (outbound message released).

> Gate check: try approving an order with no verified payment → "No verified payment received — cannot send to delivery." No delivery row is created. (Covered by tests.)

---

## 6. Show the khata ledger, audit log and daily summary (≈30s)

- **Khata Ledger:** Verma Stores outstanding updated (paid 500, remainder on khata); overdue days and available credit shown per customer.
- **Audit Log:** filter by the order ID — 8 steps with latency and model used; SIE embed/rerank calls visible (mock or live).
- **Daily Summary:** orders today, order value, money received (Rs 500 verified), khata outstanding, low-stock count.

---

## 7. Show a failure: duplicate payment blocked, sent to shopkeeper (≈30s)

Fire the same webhook again with the **same UPI reference** `UPI-DEMO`:

`POST /webhook/payment?order_id=<id>&amount=500&reference=UPI-DEMO&status=success`

Result: `success: false, error: "Duplicate payment reference"`, duplicate = true. The shopkeeper gets an audit alert (`shopkeeper_alert`) and the payment stays unverified — no double credit, no balance change.

Optionally also show: over-limit khata — add an item that pushes `customer.khata_balance + order > credit_limit` → decision `HOLD`, order goes to approval queue, shopkeeper must "approve khata" manually; until then, no delivery request.

---

## Closing line (≈15s)

"Everything the customer sees — items, prices, totals, delivery dates, khata split — is read from the database at reply time. The agent acts (matches, decides, proposes), but nothing commits money or creates a delivery without the shopkeeper's approval, and duplicate payments are blocked by single-use UPI references."

---

## Judges' checklist (what this demo shows)

- [ ] Real problem: kirana wholesale order taking on WhatsApp
- [ ] Agent actually acts: full pipeline runs end to end
- [ ] Messy input: Bengali-English mix handled
- [ ] Superlinked used meaningfully: embed + rerank matching, GLiNER extraction, generate reply, guard
- [ ] Safe money flow: webhook-verified only, duplicates blocked, khata gate before delivery
- [ ] No hard-coded answers: all numbers from DB; fallback when LLM unavailable
- [ ] Working live demo + clear README: this script + README.md
- [ ] Good shopkeeper UX: approval queue, alerts, ledger, daily summary
- [ ] Honest limits: payments/chat simulated; real = WhatsApp Business API + Razorpay/UPI webhook
- [ ] Clean repo: `.env` gitignored, no keys committed
