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
import streamlit.components.v1 as components
import requests
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime
import json

# ── Config ────────────────────────────────────────────────────────────────────
import os as _os
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))
from utils.theme import load_css, get_theme

API = _os.environ.get("API_BASE_URL", "http://localhost:8000")

st.set_page_config(
    page_title="WhatsApp Order Desk",
    page_icon="🛒",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Theme ─────────────────────────────────────────────────────────────────────
load_css(get_theme())

# ── Google Stitch pages (themes/light) ───────────────────────────────────────
# Embedded edge-to-edge: fit the iframe to the viewport so there is exactly ONE
# scrollbar, no blank strip above the design, and nothing cut off.
#
# NOTE ON OWNERSHIP - do not re-add these two rules here, `frontend/light.css`
# and `frontend/dark.css` already define them (and they carry !important, so
# they win anyway):
#     .block-container { padding: 0 !important; max-width: none; width: 100% }
#     #MainMenu, footer, header, .stDeployButton { visibility: hidden !important }
# Keeping them in ONE place is what stops the two stylesheets fighting.
st.markdown(
    """
    <style>
    /* display:block stops the inline line-box descender that adds ~6px of
       phantom height below the frame (vertical-align:baseline). */
    iframe { border: none; width: 100%; height: 100vh !important; display: block; }
    /* components.html(height=900) also pins the element container with
       `flex: 0 0 900px`. In a column flexbox flex-basis beats `height`, so
       both must be overridden or 95px of empty container overflows below the
       frame and re-introduces the outer scrollbar. */
    div[data-testid="stElementContainer"]:has(> iframe) {
      height: 100vh !important;
      min-height: 0 !important;
      flex: 0 0 100vh !important;
    }
    /* The <style>-only markdown blocks (the theme CSS injections) have zero
       content but still occupy flex space, leaving a blank strip above the
       embedded page. Hide them entirely - their styles still apply. */
    div[data-testid="stElementContainer"]:has(> div[data-testid="stMarkdown"] style) {
      display: none !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# The Stitch exports are read straight off disk (never f-string / .format()-ed,
# because the { } inside the CSS and the Tailwind config would break Python's
# formatter). Two locations are searched so the app works both locally and
# once the folder is vendored INTO the repo - Render only ships the repo, so
# the sibling `themes/light` folder is not available there.
_HERE = _Path(__file__).resolve().parent      # .../whatsapp-order-desk/frontend
_REPO = _HERE.parent                          # .../whatsapp-order-desk
# The repo nests two levels deep (<root>/infer-a-thon-2026/whatsapp-order-desk)
# while the Stitch exports sit at <root>/themes/light, so the local candidate
# needs _REPO.parent.parent - NOT _REPO.parent, which stops at
# infer-a-thon-2026 and finds nothing.
_ROOT = _REPO.parent.parent
_STITCH_CANDIDATES = (
    _ROOT / "themes" / "light",               # workspace root (local layout)
    _REPO / "themes" / "light",               # vendored into the repo
    _HERE / "stitch" / "light",               # vendored under frontend/
)
_STITCH_DIR = next((c for c in _STITCH_CANDIDATES if c.is_dir()), None)


def render_stitch_page(filename: str) -> None:
    """Embed one Google Stitch HTML page inside Streamlit's iframe."""
    if _STITCH_DIR is None:
        st.error(
            "Stitch page folder not found. Looked in:\n\n"
            + "\n".join(f"- `{c}`" for c in _STITCH_CANDIDATES)
        )
        return
    path = _STITCH_DIR / filename
    if not path.exists():
        st.error(f"Stitch page not found: `{path}`")
        return
    html = path.read_text(encoding="utf-8")
    session_id = json.dumps(st.session_state["session_id"])
    api_base = json.dumps(API)
    session_script = f"""
    <script>
      window.ORDERDESK_SESSION_ID = {session_id};
      const orderdeskFetch = window.fetch.bind(window);
      window.fetch = function (input, init) {{
        init = init || {{}};
        const headers = new Headers(init.headers || {{}});
        headers.set("X-Session-ID", window.ORDERDESK_SESSION_ID);
        return orderdeskFetch(input, Object.assign({{}}, init, {{ headers: headers }}));
      }};
    </script>
    """
    html = html.replace(
        "var API_BASE = 'http://localhost:8000';",
        f"var API_BASE = {api_base};",
        1,
    )
    html = html.replace("</head>", session_script + "</head>", 1)
    html = html.replace(
        "</head>",
        "<style>aside { display: none !important; }</style></head>",
        1,
    )
    # height=900 + scrolling=True as specified; the CSS above fits the frame to
    # the viewport so the design scrolls inside it instead of double-scrolling.
    components.html(html, height=900, scrolling=True)


# ── New session: clear all state on each fresh browser load ───────────────────
if "session_id" not in st.session_state:
    # First time this session loads - reset everything
    import uuid as _uuid
    st.session_state["session_id"] = str(_uuid.uuid4())
    # Clear any leftover state from previous sessions
    for _key in list(st.session_state.keys()):
        if _key not in ("session_id", "theme"):
            del st.session_state[_key]
    st.session_state["page"] = "📥 Inbox / Simulator"
    st.session_state["last_order_id"] = None
    st.session_state["eval_results"] = None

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
    "ANSWERED": "💬",
    None: "⏳",
}


def status_badge(status: str) -> str:
    color = STATUS_COLORS.get(status, "#808080")
    return f'<span style="background:{color};color:white;padding:2px 8px;border-radius:12px;font-size:0.8em;font-weight:600">{status.upper()}</span>'


def api_get(path: str, params: dict = None, timeout: float = 2.0):
    try:
        r = requests.get(
            f"{API}{path}",
            params=params,
            headers={"X-Session-ID": st.session_state["session_id"]},
            timeout=timeout,
        )
        if r.ok:
            return r.json()
    except Exception:
        pass
    return None


def api_alive() -> bool:
    """Fast backend reachability check (0.8s)."""
    try:
        r = requests.get(f"{API}/config", timeout=0.8)
        return r.ok
    except Exception:
        return False


@st.cache_data(ttl=5, show_spinner=False)
def cached_api_alive() -> bool:
    return api_alive()


def api_post(path: str, json_data: dict = None, files=None, data=None, params=None):
    try:
        r = requests.post(
            f"{API}{path}", json=json_data, files=files, data=data,
            params=params,
            headers={"X-Session-ID": st.session_state["session_id"]},
            timeout=10,
        )
        return r.json(), r.ok
    except Exception as e:
        return {"error": str(e)}, False


def render_stock_assistant():
    st.subheader("WhatsApp stock-report simulator")
    st.caption(
        "Report received, damaged, spoiled, or expired stock by text, voice, or "
        "a product-label photo. Clear reports update inventory automatically; "
        "ambiguous reports leave stock unchanged. This is a simulator, not a "
        "live company WhatsApp connection."
    )

    with st.container(border=True):
        report_text = st.text_area(
            "Text report",
            placeholder="Example: 3 Maggi Masala 12-pack boxes are spoiled",
            height=90,
            key="stock_assistant_text",
        )
        recorded_audio = st.audio_input("Record a voice report")
        uploaded_audio = st.file_uploader(
            "Or upload a voice note",
            type=["wav", "mp3", "ogg", "m4a", "flac", "webm"],
            key="stock_assistant_audio",
        )
        image = st.file_uploader(
            "Product label or report photo",
            type=["jpg", "jpeg", "png", "webp"],
            key="stock_assistant_image",
        )
        st.caption(
            "A photo can help read a label; include the action and quantity in "
            "your text or voice report."
        )

        if st.button("Process report and update stock", type="primary"):
            audio = uploaded_audio or recorded_audio
            if not report_text.strip() and audio is None and image is None:
                st.error("Add a text, voice, or image report first.")
            else:
                files = {}
                if audio is not None:
                    files["audio"] = (
                        audio.name or "recording.wav",
                        audio.getvalue(),
                        audio.type or "audio/wav",
                    )
                if image is not None:
                    files["image"] = (
                        image.name,
                        image.getvalue(),
                        image.type or "image/jpeg",
                    )
                try:
                    response = requests.post(
                        f"{API}/stock/assistant/report",
                        data={"text": report_text},
                        files=files or None,
                        headers={"X-Session-ID": st.session_state["session_id"]},
                        timeout=90,
                    )
                except requests.RequestException as e:
                    st.error(f"Could not reach the stock service: {e}")
                else:
                    try:
                        result = response.json()
                    except ValueError:
                        st.error(
                            f"Stock service returned an unreadable response "
                            f"(HTTP {response.status_code})."
                        )
                    else:
                        if not response.ok:
                            st.error(
                                result.get(
                                    "detail",
                                    "The report could not be processed; stock was not updated.",
                                )
                            )
                        else:
                            st.success(result.get("message", "Stock report applied."))
                            st.caption(
                                f"Action: {result.get('action')} · "
                                f"Reason: {result.get('reason')} · "
                                f"Processor: {result.get('model_used')}"
                            )
                            if result.get("transcript"):
                                st.write("**Transcript:**", result["transcript"])
                            if result.get("image_text"):
                                st.write("**Text read from image:**", result["image_text"])
                            if result.get("fillable_orders"):
                                st.info(
                                    f"{len(result['fillable_orders'])} pending "
                                    "order(s) may now be fillable."
                                )

def render_session_orders():
    st.title("Order tracker")
    orders = api_get("/orders", timeout=10)
    if orders is None:
        st.error("Could not load this session's orders. Check that the API is running.")
        return
    if not orders:
        st.info("No orders in this browser session yet.")
        return

    st.dataframe(pd.DataFrame(orders), use_container_width=True, hide_index=True)
    order_id = st.selectbox("Order details", [order["id"] for order in orders])
    order = api_get(f"/orders/{order_id}", timeout=10)
    if order:
        st.json(order)


def render_session_approvals():
    st.title("Approval queue")
    approvals = api_get("/approvals", timeout=10)
    if approvals is None:
        st.error("Could not load this session's approvals. Check that the API is running.")
        return
    if not approvals:
        st.info("No orders are awaiting approval in this browser session.")
        return

    for approval in approvals:
        order_id = approval["order_id"]
        with st.expander(f"{approval.get('buyer') or 'Order'} · {order_id}"):
            st.write(approval.get("reasons", []))
            st.json(approval)
            approve_col, reject_col = st.columns(2)
            if approve_col.button("Approve", key=f"approve-{order_id}"):
                result, ok = api_post(
                    f"/orders/{order_id}/approve",
                    json_data={"action": "approve", "approved_by": "owner"},
                )
                if ok:
                    st.success("Order approved.")
                    st.rerun()
                else:
                    st.error(result.get("detail", result.get("error", "Approval failed.")))
            if reject_col.button("Reject", key=f"reject-{order_id}"):
                result, ok = api_post(
                    f"/orders/{order_id}/approve",
                    json_data={
                        "action": "reject",
                        "approved_by": "owner",
                        "rejection_reason": "Rejected in dashboard",
                    },
                )
                if ok:
                    st.success("Order rejected.")
                    st.rerun()
                else:
                    st.error(result.get("detail", result.get("error", "Rejection failed.")))


def render_session_payments():
    st.title("Payments & dues")
    with st.form("session-payment-form"):
        order_id = st.text_input("Order ID")
        amount = st.number_input("Amount (₹)", min_value=0.01, step=1.0)
        reference = st.text_input("UPI reference")
        submitted = st.form_submit_button("Record simulated payment")
    if submitted:
        result, ok = api_post(
            "/payments/simulate",
            data={"order_id": order_id, "amount": amount, "reference": reference},
        )
        if ok:
            st.success("Payment recorded as pending verification.")
        else:
            st.error(result.get("detail", result.get("error", "Payment could not be recorded.")))

    payments = api_get("/payments", timeout=10)
    if payments is None:
        st.error("Could not load this session's payments. Check that the API is running.")
    elif payments:
        st.dataframe(pd.DataFrame(payments), use_container_width=True, hide_index=True)
    else:
        st.info("No payments in this browser session yet.")


def render_session_summary():
    st.title("Daily summary")
    summary = api_get("/api/daily-summary", timeout=10)
    if summary is None:
        st.error("Could not load this session's summary. Check that the API is running.")
        return

    cols = st.columns(4)
    cols[0].metric("Orders", summary["orders"])
    cols[1].metric("Order value", f"₹{summary['order_value']:,.2f}")
    cols[2].metric("Payments received", f"₹{summary['money_received']:,.2f}")
    cols[3].metric("Khata outstanding", f"₹{summary['khata_outstanding']:,.2f}")
    st.caption(f"Session report for {summary['date']}")
    if summary["orders"] == 0 and summary["money_received"] == 0:
        st.info("No order or payment activity in this browser session today.")
    if summary["low_stock_items"]:
        st.subheader("Low-stock products")
        st.dataframe(
            pd.DataFrame(summary["low_stock_items"]),
            use_container_width=True,
            hide_index=True,
        )


def render_session_khata():
    st.title("Khata ledger")
    orders = api_get("/orders", timeout=10)
    payments = api_get("/payments", timeout=10)
    if orders is None or payments is None:
        st.error("Could not load this session's ledger. Check that the API is running.")
        return
    if not orders:
        st.info("No khata or order activity in this browser session yet.")
        return

    verified_by_order = {}
    for payment in payments:
        if payment["status"] == "verified" and payment["order_id"]:
            verified_by_order[payment["order_id"]] = (
                verified_by_order.get(payment["order_id"], 0)
                + float(payment["amount"])
            )
    ledger = [
        {
            "order_id": order["id"],
            "buyer": order["buyer"],
            "order_value": float(order["total_value"] or 0),
            "verified_paid": verified_by_order.get(order["id"], 0),
            "session_balance": max(
                0,
                float(order["total_value"] or 0)
                - verified_by_order.get(order["id"], 0),
            ),
            "status": order["status"],
        }
        for order in orders
    ]
    st.dataframe(pd.DataFrame(ledger), use_container_width=True, hide_index=True)


def render_session_audit():
    st.title("Audit log")
    entries = api_get("/audit", timeout=10)
    if entries is None:
        st.error("Could not load this session's audit log. Check that the API is running.")
    elif entries:
        st.dataframe(pd.DataFrame(entries), use_container_width=True, hide_index=True)
    else:
        st.info("No audit events in this browser session yet.")


def render_session_stock():
    rows = api_get("/stock", timeout=10)
    if rows is None:
        st.error("Could not load catalogue stock. Check that the API is running.")
    elif rows:
        columns = ["sku", "name", "stock", "reserved", "available", "status"]
        st.dataframe(
            pd.DataFrame(rows)[columns],
            use_container_width=True,
            hide_index=True,
        )


# ── Page / navigation state ───────────────────────────────────────────────────────────────────
if "page" not in st.session_state:
    st.session_state["page"] = "📥 Inbox / Simulator"

_PAGE_BY_KEY = {
    "inbox": "📥 Inbox / Simulator",
    "order": "📋 Order Tracker",
    "approvals": "✅ Approval Queue",
    "stock": "📦 Stock Manager",
    "payments": "💰 Payments & Dues",
    "summary": "📊 Daily Summary",
    "khata": "📒 Khata Ledger",
    "audit": "📜 Audit Log",
    "config": "⚙️ Config & Metrics",
}

_PAGE_OPTIONS = list(_PAGE_BY_KEY.values())
if "page_navigation" not in st.session_state:
    _page_key = st.query_params.get("page")
    st.session_state["page"] = _PAGE_BY_KEY.get(
        _page_key, st.session_state["page"]
    )
    st.session_state["page_navigation"] = st.session_state["page"]

with st.sidebar:
    st.markdown("### 🛒 Order Desk")
    st.caption("WhatsApp Operations")
    st.markdown("**Workspace**")
    st.radio(
        "Workspace navigation",
        options=_PAGE_OPTIONS,
        key="page_navigation",
        label_visibility="collapsed",
    )

st.session_state["page"] = st.session_state["page_navigation"]

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 1: INBOX / SIMULATOR
# ══════════════════════════════════════════════════════════════════════════════
if st.session_state["page"] == "📥 Inbox / Simulator":
    render_stitch_page("daily_simulator.html")


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 2: ORDER TRACKER
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📋 Order Tracker":
    render_session_orders()

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 3: APPROVAL QUEUE
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "✅ Approval Queue":
    render_session_approvals()
# ══════════════════════════════════════════════════════════════════════════════
# PAGE 4: STOCK MANAGER
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📦 Stock Manager":
    render_stock_assistant()
    render_session_stock()

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 5: PAYMENTS & DUES
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "💰 Payments & Dues":
    render_session_payments()

# ══════════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════════
# PAGE 5.5: DAILY SUMMARY
# ═══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📊 Daily Summary":
    render_session_summary()
# PAGE 5.6: KHATA LEDGER
# ═══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📒 Khata Ledger":
    render_session_khata()
# PAGE 6: AUDIT LOG
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📜 Audit Log":
    render_session_audit()

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 7: CONFIG & METRICS
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "⚙️ Config & Metrics":
    render_stitch_page("configure.html")

