"""
streamlit_app.py — The full dashboard for the WhatsApp Order Desk Agent.

Screens:
  1. 📥 Inbox / Simulator  — send messages, see live pipeline
  2. 📋 Order Tracker      — all orders, status, filters
  3. 🔍 Order Detail       — full order breakdown
  4. ✅ Approval Queue     — approve / reject with one click
  5. 📦 Stock Manager      — real-time stock, restock, history
  6. 💰 Payments & Dues    — customer ledger, overdue alerts
  7. 📜 Audit Log          — every step, latency, cost
  8. ⚙️  Config & Metrics  — thresholds, model map, eval
"""

import streamlit as st
import requests
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime
import time
import json

# ── Config ────────────────────────────────────────────────────────────────────
import os as _os
API = _os.environ.get("API_BASE_URL", "http://localhost:8000")

st.set_page_config(
    page_title="WhatsApp Order Desk",
    page_icon="🛒",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Status badge styling ──────────────────────────────────────────────────────
STATUS_COLORS = {
    "received":          "#808080",
    "reading":           "#4A90D9",
    "extracting":        "#4A90D9",
    "matching":          "#4A90D9",
    "deciding":          "#4A90D9",
    "awaiting_approval": "#F5A623",
    "awaiting_payment":  "#F5A623",
    "payment_verified":  "#7ED321",
    "approved":          "#7ED321",
    "partially_filled":  "#9B59B6",
    "rejected":          "#D0021B",
    "cancelled":         "#D0021B",
    "on_hold":           "#F5A623",
    "asking":            "#4A90D9",
    "completed":         "#27AE60",
}

DECISION_ICONS = {
    "ACCEPT": "✅",
    "PARTIAL": "🟡",
    "HOLD": "🔴",
    "ASK": "❓",
    "NO_MATCH": "⛔",
    None: "⏳",
}


def status_badge(status: str) -> str:
    color = STATUS_COLORS.get(status, "#808080")
    return f'<span style="background:{color};color:white;padding:2px 8px;border-radius:12px;font-size:0.8em;font-weight:600">{status.upper()}</span>'


def api_get(path: str, params: dict = None, timeout: float = 2.0):
    try:
        r = requests.get(f"{API}{path}", params=params, timeout=timeout)
        if r.ok:
            return r.json()
    except Exception:
        pass
    return None


# Cache TTL is short (1s) so the dashboard reflects backend state changes
# quickly. A session-state "refresh key" lets any page bust the cache on demand
# (e.g. after an approve/reject/restock action) without waiting for TTL expiry.
if "cache_key" not in st.session_state:
    st.session_state["cache_key"] = 0


def bust_cache():
    """Increment the cache-bust key so all cached_get calls return fresh data."""
    st.session_state["cache_key"] += 1


@st.cache_data(ttl=1, show_spinner=False)
def cached_get(path: str, params: dict = None, cache_key: int = 0):
    """Cached API GET - short TTL (1s) plus cache-bust key for instant refresh."""
    # cache_key is a dummy param used only to bust the cache when it changes.
    return api_get(path, params, timeout=2.0)


def api_alive() -> bool:
    """Fast backend reachability check (0.8s)."""
    try:
        r = requests.get(f"{API}/config", timeout=0.8)
        return r.ok
    except Exception:
        return False


def api_post(path: str, json_data: dict = None, files=None, data=None, params=None):
    try:
        r = requests.post(
            f"{API}{path}", json=json_data, files=files, data=data,
            params=params, timeout=10,
        )
        return r.json(), r.ok
    except Exception as e:
        return {"error": str(e)}, False


# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.image("https://img.icons8.com/color/96/shop.png", width=60)
    st.title("Order Desk")
    st.caption("WhatsApp Agent Dashboard")
    st.divider()

    page = st.radio(
        "Navigate",
        [
            "📥 Inbox / Simulator",
            "📋 Order Tracker",
            "✅ Approval Queue",
            "📦 Stock Manager",
            "💰 Payments & Dues",
            "📜 Audit Log",
            "⚙️ Config & Metrics",
        ],
        label_visibility="collapsed",
    )
    st.divider()

    # Quick stats (cached, fast fail)
    if not api_alive():
        st.error("Backend not reachable. Run: `python -m uvicorn app.main:app --port 8000`")
        st.stop()

    orders = cached_get("/orders", {"limit": 200}, cache_key=st.session_state["cache_key"]) or []
    pending_approvals = cached_get("/approvals", cache_key=st.session_state["cache_key"]) or []
    stock_data = cached_get("/stock", cache_key=st.session_state["cache_key"]) or []

    col1, col2 = st.columns(2)
    col1.metric("Orders", len(orders))
    col2.metric("⏳ Pending", len(pending_approvals))

    low_stock = [s for s in stock_data if s.get("status") in ("low", "critical")]
    if low_stock:
        st.warning(f"⚠️ {len(low_stock)} low-stock SKUs")
    else:
        st.success("✅ Stock OK")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 1: INBOX / SIMULATOR
# ══════════════════════════════════════════════════════════════════════════════
if page == "📥 Inbox / Simulator":
    st.header("📥 Inbox / Simulator")
    st.caption("Send a message as a buyer and watch the pipeline process it in real time.")

    col_chat, col_pipeline = st.columns([1, 1])

    with col_chat:
        st.subheader("Send a Message")
        with st.form("send_msg"):
            buyer_name = st.text_input("Buyer / Shop Name", placeholder="Sharma ji kirana")
            msg_type = st.selectbox("Message Type", ["text", "voice", "image", "pdf"])
            content = st.text_area(
                "Message Text",
                placeholder="bhaiya Maggi 12 wala box 5, Surf 1kg 2 bhej dena kal",
                height=100,
            )
            uploaded_file = None
            if msg_type in ("voice", "image", "pdf"):
                uploaded_file = st.file_uploader(
                    "Upload File",
                    type=["wav", "mp3", "jpg", "jpeg", "png", "pdf"],
                )
            submitted = st.form_submit_button("📤 Send", use_container_width=True)

        if submitted:
            form_data = {
                "buyer_raw": buyer_name,
                "msg_type": msg_type,
                "content": content or "",
            }
            files = {}
            if uploaded_file:
                files["file"] = (uploaded_file.name, uploaded_file.read(), uploaded_file.type)

            with st.spinner("Sending..."):
                resp, ok = api_post("/webhook/message", data=form_data, files=files if files else None)

            if ok:
                order_id = resp.get("order_id", "")
                st.success(f"✅ Received! Order ID: `{order_id}`")
                st.session_state["last_order_id"] = order_id
            else:
                detail = resp.get("detail", str(resp))
                if "Duplicate" in str(detail):
                    st.warning("⚠️ Duplicate message detected. Same order already exists.")
                else:
                    st.error(f"Error: {detail}")

        # Quick demo messages
        st.subheader("Demo Messages")
        demos = [
            ("Case 1 — Hinglish order", "Sharma ji", "text",
             "bhaiya Maggi 12 wala box 5, Surf 1kg 2 bhej dena kal"),
            ("Case 4 — Ambiguous item", "Gupta General Store", "text",
             "Surf 1kg 2 packet chahiye"),
            ("Case 5 — Over credit limit", "Verma Stores", "text",
             "Aata 10kg 10 bag, Rice 25kg 5 bag chahiye"),
            ("Query (not an order)", "Patel Super Bazaar", "text",
             "bhai kya Maggi ka stock hai?"),
        ]
        for label, buyer, mtype, msg in demos:
            if st.button(f"▶ {label}", use_container_width=True):
                form_data = {"buyer_raw": buyer, "msg_type": mtype, "content": msg}
                resp, ok = api_post("/webhook/message", data=form_data)
                if ok:
                    st.session_state["last_order_id"] = resp.get("order_id", "")
                    st.success(f"Sent: `{resp.get('order_id')}`")
                else:
                    st.warning(resp.get("detail", str(resp)))

        # ── Payment simulator: honest demo, no peeking inside UPI ─────────────
        st.divider()
        st.subheader("💳 Send Payment (simulated)")
        st.caption(
            "We cannot see money inside a UPI app. This only saves an UNVERIFIED "
            "attempt for the shopkeeper. A screenshot is not proof — only a "
            "provider webhook can confirm money."
        )
        with st.form("send_payment"):
            pay_order = st.text_input(
                "Order ID", value=st.session_state.get("last_order_id", "")
            )
            pay_amount = st.number_input("Amount (Rs)", min_value=0.0, step=100.0)
            pay_ref = st.text_input("UPI Reference", placeholder="UPI123456789")
            pay_shot = st.file_uploader(
                "Screenshot (optional — NEVER proof of payment)",
                type=["jpg", "jpeg", "png"],
            )
            pay_sent = st.form_submit_button(
                "💾 Save pending payment", use_container_width=True
            )

        if pay_sent:
            pay_files = None
            if pay_shot:
                pay_files = {
                    "screenshot": (pay_shot.name, pay_shot.read(), pay_shot.type)
                }
            resp, ok = api_post(
                "/payments/simulate",
                data={
                    "order_id": pay_order,
                    "amount": pay_amount,
                    "reference": pay_ref,
                },
                files=pay_files,
            )
            if ok:
                st.session_state["last_payment_ref"] = pay_ref
                st.success(
                    f"Pending payment saved (ref {pay_ref}). Awaiting the provider "
                    "webhook — not verified."
                )
            else:
                st.warning(resp.get("detail", str(resp)))

        if st.button("⚡ Mock payment gateway (fire webhook)", use_container_width=True):
            ref = st.session_state.get("last_payment_ref") or pay_ref
            resp, ok = api_post(
                "/webhook/payment",
                params={
                    "order_id": pay_order,
                    "amount": pay_amount,
                    "reference": ref,
                    "status": "success",
                },
            )
            if ok:
                st.success(f"Webhook result: {resp.get('status', 'processed')}")
                if resp.get("next_action") == "ask_remainder":
                    st.warning(
                        "Short payment — ask the customer about Rs. "
                        f"{resp.get('remainder', 0):g} remaining."
                    )
                if resp.get("shopkeeper_alert"):
                    st.error("Shopkeeper alerted: extra money received.")
                bust_cache()
            else:
                st.error(str(resp.get("detail", resp)))

        alerts = cached_get(
            "/audit",
            {"step": "shopkeeper_alert", "limit": 10},
            cache_key=st.session_state["cache_key"],
        ) or []
        if alerts:
            st.caption(f"🔔 {len(alerts)} shopkeeper alert(s)")
            for a in alerts[:3]:
                st.warning(str(a.get("error_message") or a.get("output_summary")))

    with col_pipeline:
        st.subheader("Pipeline View")
        last_id = st.session_state.get("last_order_id")
        if last_id:
            st.caption(f"Tracking: `{last_id}`")
            # Auto-refresh pipeline: poll for up to ~5 seconds, then show refresh button
            import time as _time
            detail = None
            for _ in range(10):
                detail = api_get(f"/orders/{last_id}")
                if detail:
                    break
                _time.sleep(0.5)

            # Auto-refresh trigger: if pipeline still running, schedule a rerun
            status_val = detail.get("status", "unknown") if detail else "unknown"
            if status_val in ("received", "reading", "extracting", "matching", "deciding", "awaiting_approval", "asking"):
                # Pipeline still active — auto-refresh after 2 seconds
                _time.sleep(2)
                st.rerun()

            if detail:
                status = detail.get("status", "unknown")
                decision = detail.get("decision")
                st.markdown(
                    f"**Status:** {status_badge(status)} "
                    f"**Decision:** {DECISION_ICONS.get(decision, '?')} {decision or 'pending'}",
                    unsafe_allow_html=True,
                )
                # Audit steps as a mini timeline
                audit = detail.get("audit", [])
                if audit:
                    for step in audit:
                        icon = "✅" if step.get("success") else "❌"
                        ms = step.get("latency_ms", "")
                        model = step.get("model_used") or ""
                        sie_badge = "🔷 SIE " if any(
                            key in model for key in (
                                "bge-m3", "reranker", "Qwen3", "granite", "gliner",
                            )
                        ) else ""
                        st.markdown(
                            f"{icon} **{step['step'].upper()}** "
                            f"{'— ' + str(ms) + 'ms' if ms else ''} "
                            f"— {(step.get('output_summary') or '')[:200]}"
                        )
                        if model:
                            st.caption(f"{sie_badge}model: {model}")
                else:
                    st.info("Pipeline still running... refresh in a moment.")

                # Outbound message
                msg_out = detail.get("outbound_message")
                if msg_out:
                    st.divider()
                    st.markdown("**📤 Reply to Buyer:**")
                    st.info(msg_out.get("text", ""))
                    guard_v = msg_out.get("guard_verdict", "")
                    guard_p = msg_out.get("guard_prob_unsafe", 0)
                    guard_color = "🟢" if guard_v == "pass" else "🔴"
                    st.caption(f"{guard_color} Guard: {guard_v} (unsafe prob: {guard_p:.2f})")

                if st.button("🔄 Refresh"):
                    st.rerun()
            else:
                st.info("No data yet — pipeline may still be starting.")
        else:
            st.info("Send a message on the left to see the pipeline here.")

    # Recent messages table
    st.divider()
    st.subheader("Recent Orders")
    if orders:
        df = pd.DataFrame(orders[:15])
        for col in ["created_at", "updated_at"]:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col]).dt.strftime("%d %b %H:%M")
        st.dataframe(df, use_container_width=True, hide_index=True)


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 2: ORDER TRACKER
# ══════════════════════════════════════════════════════════════════════════════
elif page == "📋 Order Tracker":
    st.header("📋 Order Tracker")

    # Filters
    col1, col2, col3 = st.columns(3)
    status_filter = col1.selectbox(
        "Filter by Status",
        ["All"] + list(STATUS_COLORS.keys()),
        index=0,
    )
    search = col3.text_input("Search Buyer", "")

    all_orders = cached_get("/orders", {"limit": 200, "status": status_filter if status_filter != "All" else None}, cache_key=st.session_state["cache_key"]) or []

    if search:
        all_orders = [o for o in all_orders if search.lower() in str(o.get("buyer", "")).lower()]

    if not all_orders:
        st.info("No orders found.")
    else:
        # Status summary
        status_counts = {}
        for o in all_orders:
            s = o.get("status", "unknown")
            status_counts[s] = status_counts.get(s, 0) + 1

        cols = st.columns(min(len(status_counts), 6))
        for i, (s, count) in enumerate(status_counts.items()):
            color = STATUS_COLORS.get(s, "#808080")
            cols[i % 6].markdown(
                f'<div style="background:{color};color:white;text-align:center;padding:8px;border-radius:8px;">'
                f'<b>{count}</b><br><small>{s}</small></div>',
                unsafe_allow_html=True,
            )

        st.divider()

        # Orders table
        for order in all_orders:
            dec = order.get("decision")
            status = order.get("status", "")
            created = order.get("created_at", "")[:16].replace("T", " ")

            with st.expander(
                f"{DECISION_ICONS.get(dec, '⏳')} {order['id']}  |  "
                f"{order.get('buyer', 'Unknown')}  |  "
                f"{status.upper()}  |  "
                f"Rs. {order.get('total_value') or 0:.0f}  |  {created}"
            ):
                detail = api_get(f"/orders/{order['id']}")
                if detail:
                    c1, c2 = st.columns(2)
                    c1.markdown(f"**Source:** {detail.get('source_type')} / {detail.get('source_language')}")
                    c1.markdown(f"**Message:** {(detail.get('raw_text') or '')[:200]}")
                    c2.markdown(f"**Decision:** {DECISION_ICONS.get(dec, '?')} **{dec}**")
                    for r in detail.get("decision_reasons", []):
                        c2.warning(r)

                    items = detail.get("items", [])
                    if items:
                        st.markdown("**Items:**")
                        item_rows = []
                        for it in items:
                            score = it.get("match_score") or 0
                            score_bar = "🟢" if score >= 0.80 else "🟡" if score >= 0.50 else "🔴"
                            item_rows.append({
                                "Raw Text": it["raw_text"],
                                "SKU": it.get("sku", "?"),
                                "Name": it.get("name", "No Match"),
                                "Requested": it.get("qty_requested"),
                                "Filled": it.get("qty_filled"),
                                "Pending": it.get("qty_pending"),
                                "Score": f"{score_bar} {score:.2f}",
                                "Status": it.get("item_status"),
                            })
                        st.dataframe(pd.DataFrame(item_rows), use_container_width=True, hide_index=True)

                    msg_out = detail.get("outbound_message")
                    if msg_out:
                        st.markdown(f"**Reply:** `{(msg_out.get('text') or '')[:200]}`")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 3: APPROVAL QUEUE
# ══════════════════════════════════════════════════════════════════════════════
elif page == "✅ Approval Queue":
    st.header("✅ Approval Queue")
    st.caption("Every order that commits money waits here for your decision.")

    queue = api_get("/approvals") or []

    if not queue:
        st.success("🎉 No orders pending approval.")
    else:
        st.info(f"**{len(queue)} order(s) waiting for approval.**")

        for order in queue:
            oid = order.get("order_id", "?")
            buyer = order.get("buyer", "Unknown")
            decision = order.get("decision", "?")
            total = order.get("total_value") or 0
            reasons = order.get("reasons", [])

            with st.container():
                st.markdown(f"---")
                col_info, col_actions = st.columns([3, 1])

                with col_info:
                    st.markdown(f"### {DECISION_ICONS.get(decision, '?')} {oid}")
                    st.markdown(f"**Buyer:** {buyer}  |  **Decision:** {decision}  |  **Value:** Rs. {total:.0f}")
                    for r in reasons:
                        if "HOLD" in decision or "overdue" in r.lower() or "credit" in r.lower():
                            st.error(f"⚠️ {r}")
                        else:
                            st.warning(f"ℹ️ {r}")

                    items = order.get("items", [])
                    if items:
                        item_df = pd.DataFrame([{
                            "Product": i.get("name", i.get("sku", "?")),
                            "Requested": i.get("qty_requested"),
                            "To Fill": i.get("qty_filled"),
                            "Match Score": f"{i.get('match_score') or 0:.2f}",
                        } for i in items])
                        st.dataframe(item_df, use_container_width=True, hide_index=True)

                with col_actions:
                    st.markdown("**Action**")
                    approver = st.text_input("Your Name", value="Owner", key=f"approver_{oid}")

                    if st.button("✅ APPROVE", key=f"approve_{oid}", use_container_width=True):
                        resp, ok = api_post(
                            f"/orders/{oid}/approve",
                            json_data={"action": "approve", "approved_by": approver},
                        )
                        if ok:
                            st.success(f"✅ Approved!")
                            bust_cache()
                            st.rerun()
                        else:
                            st.error(str(resp.get("detail", resp)))

                    if st.button(
                        "💳 APPROVE KHATA",
                        key=f"approve_khata_{oid}",
                        use_container_width=True,
                    ):
                        resp, ok = api_post(
                            f"/orders/{oid}/approve",
                            json_data={
                                "action": "approve_khata",
                                "approved_by": approver,
                            },
                        )
                        if ok:
                            st.success("Approved with khata; delivery requested.")
                            bust_cache()
                            st.rerun()
                        else:
                            st.error(str(resp.get("detail", resp)))

                    reject_reason = st.text_input("Reject Reason", key=f"rr_{oid}", placeholder="optional")
                    if st.button("❌ REJECT", key=f"reject_{oid}", use_container_width=True):
                        resp, ok = api_post(
                            f"/orders/{oid}/approve",
                            json_data={"action": "reject", "approved_by": approver, "rejection_reason": reject_reason},
                        )
                        if ok:
                            st.warning("❌ Rejected.")
                            bust_cache()
                            st.rerun()
                        else:
                            st.error(str(resp))

                    if st.button("📦 COMPLETE (Delivered)", key=f"complete_{oid}", use_container_width=True):
                        resp, ok = api_post(
                            f"/orders/{oid}/approve",
                            json_data={"action": "complete", "approved_by": approver},
                        )
                        if ok:
                            st.info("Marked as delivered.")
                            bust_cache()
                            st.rerun()
                        else:
                            st.error(str(resp))


    # Failed approvals: the order stayed awaiting_payment. Give the owner
    # explicit Approve-khata / Reject actions right on the alert.
    blocked = cached_get(
        "/audit",
        {"step": "approval_blocked", "limit": 10},
        cache_key=st.session_state["cache_key"],
    ) or []
    if blocked:
        st.divider()
        st.subheader("🚫 Approval Blocked — needs your decision")
        owner = st.text_input("Your Name (blocked orders)", value="Owner", key="blocked_owner")
        for b in blocked:
            oid = b.get("order_id") or "?"
            st.error(f"**{oid}:** {b.get('error_message') or b.get('output_summary')}")
            c1, c2 = st.columns(2)
            if c1.button("💳 Approve khata", key=f"blocked_khata_{b.get('id')}"):
                api_post(
                    f"/orders/{oid}/approve",
                    json_data={"action": "approve_khata", "approved_by": owner},
                )
                bust_cache()
                st.rerun()
            if c2.button("❌ Reject", key=f"blocked_reject_{b.get('id')}"):
                api_post(
                    f"/orders/{oid}/approve",
                    json_data={"action": "reject", "approved_by": owner},
                )
                bust_cache()
                st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 4: STOCK MANAGER
# ══════════════════════════════════════════════════════════════════════════════
elif page == "📦 Stock Manager":
    st.header("📦 Stock Manager")

    tab_live, tab_restock, tab_history = st.tabs(["📊 Live Stock", "➕ Add Restock", "📜 History"])

    with tab_live:
        stock_data = cached_get("/stock", cache_key=st.session_state["cache_key"]) or []
        if not stock_data:
            st.error("Could not load stock data. Is the API running?")
        else:
            # Summary
            total_skus = len(stock_data)
            critical = [s for s in stock_data if s.get("status") == "critical"]
            low = [s for s in stock_data if s.get("status") == "low"]
            ok_items = [s for s in stock_data if s.get("status") == "ok"]

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Total SKUs", total_skus)
            c2.metric("🟢 OK", len(ok_items))
            c3.metric("🟡 Low", len(low))
            c4.metric("🔴 Critical", len(critical))

            # Stock table with colour
            st.markdown("### Full Catalogue Stock")
            df = pd.DataFrame(stock_data)
            if not df.empty:
                cols_show = ["sku", "name", "unit", "price", "stock", "reserved", "available", "low_stock_threshold", "status"]
                cols_show = [c for c in cols_show if c in df.columns]
                df_show = df[cols_show].copy()

                # Colour-code status
                def row_color(row):
                    if row.get("status") == "critical":
                        return ["background-color: #FFDADA"] * len(row)
                    elif row.get("status") == "low":
                        return ["background-color: #FFF3CD"] * len(row)
                    return [""] * len(row)

                st.dataframe(
                    df_show.style.apply(row_color, axis=1),
                    use_container_width=True,
                    hide_index=True,
                )

                # Bar chart
                fig = px.bar(
                    df_show,
                    x="sku",
                    y=["available", "reserved"],
                    title="Available vs Reserved Stock",
                    barmode="stack",
                    color_discrete_map={"available": "#27AE60", "reserved": "#F5A623"},
                )
                fig.update_layout(xaxis_tickangle=-45, height=350)
                st.plotly_chart(fig, use_container_width=True)

    with tab_restock:
        st.subheader("⚠️ Low Stock → Draft Supplier Order")
        low_items = cached_get(
            "/stock/low-stock", {}, cache_key=st.session_state["cache_key"]
        ) or []
        if not low_items:
            st.success("No SKUs below threshold.")
        else:
            for low in low_items:
                best = low.get("best_distributor") or {}
                st.markdown(
                    f"**{low.get('sku')} — {low.get('name') or ''}** "
                    f"stock {low.get('current_stock')} / threshold "
                    f"{low.get('low_threshold')} (short {low.get('gap')}). "
                    f"Recommended: {best.get('name') or 'no supplier mapped'} "
                    f"(reliability {best.get('reliability_score', '-')}, "
                    f"lead {best.get('lead_time_days', '-')} days)"
                )
                if best.get("id") and st.button(
                    f"📝 Draft restock order for {low.get('sku')}",
                    key=f"draft_restock_{low.get('sku')}",
                ):
                    qty = max(int(low.get("gap") or 0) * 2, int(low.get("low_threshold") or 1))
                    resp, ok = api_post(
                        "/restock-orders",
                        params={"distributor_id": best["id"]},
                        json_data=[{"sku": low["sku"], "qty": qty}],
                    )
                    if ok:
                        st.success(
                            f"Drafted restock order #{resp.get('id')} for {qty} units."
                        )
                        bust_cache()
                    else:
                        st.error(str(resp.get("detail", resp)))

        st.divider()
        st.subheader("Add Restock")
        stock_data_r = cached_get("/stock", cache_key=st.session_state["cache_key"]) or []
        sku_options = [f"{s['sku']} — {s['name']}" for s in stock_data_r]

        with st.form("restock_form"):
            selected = st.selectbox("Select Product (SKU)", sku_options)
            qty = st.number_input("Quantity to Add", min_value=1, step=1, value=10)
            supplier = st.text_input("Supplier Name", placeholder="Hindustan Unilever")
            notes = st.text_area("Notes", placeholder="Regular monthly delivery")
            submitted = st.form_submit_button("✅ Record Restock", use_container_width=True)

        if submitted and selected:
            sku = selected.split(" — ")[0]
            resp, ok = api_post(
                f"/stock/{sku}/restock",
                json_data={"quantity": int(qty), "supplier": supplier, "notes": notes},
            )
            if ok:
                st.success(f"✅ Restocked {qty} units of `{sku}`")
                bust_cache()
                fillable = resp.get("fillable_orders", [])
                if fillable:
                    st.info(f"🔔 **{len(fillable)} partial order(s) can now be filled:**")
                    for fo in fillable:
                        st.markdown(
                            f"- Order `{fo['order_id']}` for **{fo['buyer']}** — "
                            f"{fo['qty_pending']} units of {fo['product']}"
                        )
            else:
                st.error(str(resp))

    with tab_history:
        st.subheader("Stock Event History")
        stock_data_h = cached_get("/stock", cache_key=st.session_state["cache_key"]) or []
        sku_filter = st.selectbox(
            "Filter by SKU (optional)",
            ["All"] + [s["sku"] for s in stock_data_h],
        )
        history = cached_get("/stock/history/all",
            {"sku": sku_filter if sku_filter != "All" else None, "limit": 100},
            cache_key=st.session_state["cache_key"],
        ) or []

        if history:
            df_h = pd.DataFrame(history)
            df_h["created_at"] = pd.to_datetime(df_h["created_at"]).dt.strftime("%d %b %H:%M:%S")
            # Colour code
            def event_icon(et):
                icons = {
                    "restock": "🟢",
                    "reserved": "🟡",
                    "released": "⚪",
                    "sold": "🔴",
                    "adjustment": "🔧",
                    "low_stock_alert": "⚠️",
                }
                return icons.get(et, "•")
            df_h["icon"] = df_h["event_type"].map(event_icon)
            st.dataframe(df_h[["icon", "created_at", "sku", "event_type", "quantity_change", "quantity_after", "supplier", "notes", "order_id"]],
                         use_container_width=True, hide_index=True)
        else:
            st.info("No stock history yet.")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 5: PAYMENTS & DUES
# ══════════════════════════════════════════════════════════════════════════════
elif page == "💰 Payments & Dues":
    st.header("💰 Payments & Dues — Customer Ledger")

    customers = cached_get("/customers", cache_key=st.session_state["cache_key"]) or []

    if not customers:
        st.error("No customer data.")
    else:
        # Overdue alerts
        overdue = [c for c in customers if c.get("overdue_days", 0) > 30]
        if overdue:
            st.error(f"🚨 **{len(overdue)} customer(s) with invoices overdue > 30 days:**")
            for c in overdue:
                st.error(
                    f"**{c['name']}** — overdue {c['overdue_days']} days, "
                    f"Rs. {c['overdue_amount']:.0f} overdue (total outstanding Rs. {c['outstanding']:.0f})"
                )

        # Customers table
        st.subheader("All Customers")
        df_cust = pd.DataFrame(customers)
        display_cols = ["id", "name", "credit_limit", "outstanding", "available_credit", "overdue_days", "overdue_amount", "language"]
        display_cols = [c for c in display_cols if c in df_cust.columns]
        df_disp = df_cust[display_cols].copy()

        def highlight_overdue(row):
            if row.get("overdue_days", 0) > 30:
                return ["background-color: #FFDADA"] * len(row)
            elif row.get("available_credit", 999) < 1000:
                return ["background-color: #FFF3CD"] * len(row)
            return [""] * len(row)

        st.dataframe(
            df_disp.style.apply(highlight_overdue, axis=1),
            use_container_width=True,
            hide_index=True,
        )

        # Chat submissions are pending until the provider webhook arrives.
        st.subheader("Pending Payment Attempts (not verified)")
        pending_rows = []
        for c in customers:
            for p in api_get(f"/customers/{c['id']}/payments") or []:
                if p.get("status") == "pending":
                    pending_rows.append({
                        "Customer": c["name"],
                        "Order": p.get("order_id"),
                        "Amount": p.get("amount"),
                        "UPI Ref": p.get("reference"),
                        "Notes": p.get("notes"),
                    })
        if pending_rows:
            st.dataframe(pd.DataFrame(pending_rows), use_container_width=True, hide_index=True)
        else:
            st.info("No pending payment attempts.")

        st.subheader("🔔 Shopkeeper Alerts")
        pay_alerts = cached_get(
            "/audit",
            {"step": "shopkeeper_alert", "limit": 20},
            cache_key=st.session_state["cache_key"],
        ) or []
        if pay_alerts:
            for a in pay_alerts:
                st.error(str(a.get("error_message") or a.get("output_summary")))
        else:
            st.info("No payment alerts.")

        # Payment history per customer
        st.subheader("Payment History")
        selected_cust = st.selectbox("Select Customer", [c["name"] for c in customers])
        cust_id = next((c["id"] for c in customers if c["name"] == selected_cust), None)
        if cust_id:
            payments = api_get(f"/customers/{cust_id}/payments") or []
            if payments:
                df_pay = pd.DataFrame(payments)
                for col in ["date", "due_date"]:
                    if col in df_pay.columns:
                        df_pay[col] = pd.to_datetime(df_pay[col], errors="coerce").dt.strftime("%d %b %Y")

                def pay_color(row):
                    if row.get("status") in ("overdue",):
                        return ["background-color: #FFDADA"] * len(row)
                    elif row.get("status") in ("pending",):
                        return ["background-color: #FFF3CD"] * len(row)
                    return [""] * len(row)

                st.dataframe(df_pay.style.apply(pay_color, axis=1), use_container_width=True, hide_index=True)
            else:
                st.info("No payment history.")

            # Credit donut
            cust_data = next((c for c in customers if c["id"] == cust_id), {})
            used = cust_data.get("outstanding", 0)
            avail = max(0, cust_data.get("available_credit", 0))
            fig = go.Figure(go.Pie(
                labels=["Used (Rs.)", "Available (Rs.)"],
                values=[used, avail],
                hole=0.5,
                marker_colors=["#E74C3C", "#27AE60"],
            ))
            fig.update_layout(title=f"Credit: {selected_cust}", height=300)
            st.plotly_chart(fig, use_container_width=True)


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 6: AUDIT LOG
# ══════════════════════════════════════════════════════════════════════════════
elif page == "📜 Audit Log":
    st.header("📜 Audit Log")
    st.caption("Every pipeline step, every AI call, every approval — permanently recorded.")

    col1, col2 = st.columns(2)
    order_filter = col1.text_input("Filter by Order ID", "")
    limit = col2.number_input("Limit", min_value=10, max_value=500, value=100)

    audit = cached_get("/audit", {"order_id": order_filter or None, "limit": int(limit)}, cache_key=st.session_state["cache_key"]) or []

    if not audit:
        st.info("No audit entries yet. Send a message first.")
    else:
        # Summary metrics
        total_latency = sum(a.get("latency_ms") or 0 for a in audit)
        total_cost = sum(a.get("cost_usd") or 0 for a in audit)
        success_count = sum(1 for a in audit if a.get("success"))

        c1, c2, c3 = st.columns(3)
        c1.metric("Total Steps", len(audit))
        c2.metric("Avg Latency", f"{total_latency // max(len(audit), 1)} ms")
        c3.metric("SIE Cost (est.)", f"${total_cost:.4f}")

        # Step breakdown chart
        from collections import Counter
        step_counts = Counter(a.get("step", "?") for a in audit)
        fig = px.bar(
            x=list(step_counts.keys()),
            y=list(step_counts.values()),
            title="Steps by Type",
            labels={"x": "Step", "y": "Count"},
            color=list(step_counts.values()),
            color_continuous_scale="Blues",
        )
        st.plotly_chart(fig, use_container_width=True)

        # Table
        df_audit = pd.DataFrame(audit)
        if "created_at" in df_audit.columns:
            df_audit["created_at"] = pd.to_datetime(df_audit["created_at"]).dt.strftime("%d %b %H:%M:%S")
        display_cols = ["created_at", "order_id", "step", "model_used", "latency_ms", "cost_usd", "success", "output_summary"]
        display_cols = [c for c in display_cols if c in df_audit.columns]
        st.dataframe(df_audit[display_cols], use_container_width=True, hide_index=True)


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 7: CONFIG & METRICS
# ══════════════════════════════════════════════════════════════════════════════
elif page == "⚙️ Config & Metrics":
    st.header("⚙️ Config & Metrics")

    config = cached_get("/config", cache_key=st.session_state["cache_key"])
    if not config:
        st.error("API not reachable. Start the backend first: `uvicorn app.main:app --reload`")
    else:
        mode = config.get("sie_mode", "unknown")
        if mode == "mock":
            st.warning("🔶 Running in **MOCK** mode (no SIE API key set). All AI calls are simulated.")
        else:
            st.success("🟢 Connected to **SIE Serverless** (live mode)")

        col1, col2 = st.columns(2)

        with col1:
            st.subheader("Matching Thresholds")
            m = config.get("matching", {})
            st.table({
                "Threshold": ["Accept (score)", "Accept (gap)", "ASK range", "No Match below"],
                "Value": [
                    f">= {m.get('accept_score', 0.80)}",
                    f"gap >= {m.get('gap_min', 0.10)}",
                    f"{m.get('ask_range', [0.5, 0.8])}",
                    f"< {m.get('reject_below', 0.50)}",
                ],
            })

            st.subheader("Business Rules")
            r = config.get("rules", {})
            st.table({
                "Rule": [
                    "Overdue days limit", "Min order value", "Low stock default",
                    "Large-order approval limit",
                ],
                "Value": [
                    f"{r.get('overdue_days_limit', 30)} days",
                    f"Rs. {r.get('min_order_value', 200)}",
                    f"{r.get('default_low_stock_threshold', 5)} units",
                    f"Rs. {r.get('large_order_limit', 5000)}",
                ],
            })
            a = config.get("approval", {})
            st.caption(
                f"Delivery partner after approval: {a.get('delivery_partner', 'default')}"
            )

        with col2:
            st.subheader("AI Models in Use")
            models = config.get("models", {})
            st.table(pd.DataFrame([
                {"Task": k.upper(), "Model": v}
                for k, v in models.items()
            ]))

        # Pipeline Architecture diagram
        st.subheader("Pipeline Architecture")
        st.markdown("""
```
WhatsApp / Upload
     │
 [1 INGEST]      Detect type: text | voice | image | pdf
     │
 [2 READ]        voice→speech-to-text  image→OCR  pdf→markdown
     │                 parakeet          lightonocr   docling
 [3 UNDERSTAND]  Language detect + intent classify
     │
 [4 EXTRACT]     gliner2/nuner-zero  →  buyer, items, qty, unit, date
     │
 [5 MATCH]       bge-m3 embed  →  top-k  →  Qwen3 reranker  →  confidence
     │           score>=0.80 & gap>=0.10 → ACCEPT
     │           score 0.50-0.80 → ASK
     │           score <0.50 → NO MATCH
 [6 DECIDE]      Python rules: credit | overdue | stock | min-order
     │           ACCEPT | PARTIAL | HOLD | ASK
 [7 REPLY]       Qwen generate → Hinglish/Hindi/Bengali message
     │
 [8 GUARD]       granite-guardian → pass/fail + prob_unsafe
     │
 [9 APPROVE]     Human queue if commits money
     │
[10 OUTPUT]      Order JSON + Message JSON + Audit log
```
        """)

        # Eval / Accuracy table
        st.divider()
        st.subheader("Eval — Accuracy Table (30+ labelled messages)")
        if st.button("▶ Run Evaluation Test Set", use_container_width=True):
            with st.spinner("Running labelled test messages through the pipeline..."):
                try:
                    import requests as _req
                    r = _req.post(f"{API}/eval/run", timeout=120)
                    if r.ok:
                        ev = r.json()
                        st.session_state["eval_results"] = ev
                    else:
                        st.error(f"Eval failed: {r.text}")
                except Exception as e:
                    st.error(f"Eval failed: {e}")

        ev = st.session_state.get("eval_results")
        if ev:
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Match Accuracy", f"{ev['match_accuracy']}%")
            c2.metric("Extraction", f"{ev['extraction_accuracy']}%")
            c3.metric("Decision", f"{ev['decision_accuracy']}%")
            c4.metric("ASK/HOLD Correct", f"{ev['ask_hold_correctness']}%")

            cA, cB = st.columns(2)
            cA.metric("With Reranker", f"{ev['with_reranker']}%")
            cB.metric("Without Reranker", f"{ev['without_reranker']}%")

            st.dataframe(pd.DataFrame(ev["details"]), use_container_width=True, hide_index=True)

        # Order decision distribution
        all_orders_c = cached_get("/orders", {"limit": 200}, cache_key=st.session_state["cache_key"]) or []
        if all_orders_c:
            decision_counts = {}
            for o in all_orders_c:
                d = o.get("decision") or "pending"
                decision_counts[d] = decision_counts.get(d, 0) + 1
            fig = px.pie(
                names=list(decision_counts.keys()),
                values=list(decision_counts.values()),
                title="Order Decisions Distribution",
                color_discrete_sequence=px.colors.qualitative.Set3,
            )
            st.plotly_chart(fig, use_container_width=True)


