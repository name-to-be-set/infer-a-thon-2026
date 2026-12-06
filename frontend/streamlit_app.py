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
    st.session_state["cache_key"] = 0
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
        r = requests.get(f"{API}{path}", params=params, timeout=timeout)
        if r.ok:
            return r.json()
    except Exception:
        pass
    return None


# Cache dashboard reads briefly; a session-state refresh key lets any page bust
# the cache on demand.
# (e.g. after an approve/reject/restock action) without waiting for TTL expiry.
if "cache_key" not in st.session_state:
    st.session_state["cache_key"] = 0


def bust_cache():
    """Increment the cache-bust key so all cached_get calls return fresh data."""
    st.session_state["cache_key"] += 1


@st.cache_data(ttl=5, show_spinner=False)
def cached_get(path: str, params: dict = None, cache_key: int = 0):
    """Cache dashboard reads briefly; actions bust the cache immediately."""
    # cache_key is a dummy param used only to bust the cache when it changes.
    return api_get(path, params, timeout=2.0)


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
            params=params, timeout=10,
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
                            bust_cache()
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

    stock_rows = cached_get(
        "/stock",
        cache_key=st.session_state.get("cache_key", 0),
    )
    if stock_rows:
        stock_columns = [
            "sku", "name", "stock", "reserved", "available", "status",
        ]
        st.dataframe(
            pd.DataFrame(stock_rows)[stock_columns],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Live stock will appear here when the backend is available.")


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
    render_stitch_page("order.html")

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 3: APPROVAL QUEUE
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "✅ Approval Queue":
    render_stitch_page("approv_queue.html")
# ══════════════════════════════════════════════════════════════════════════════
# PAGE 4: STOCK MANAGER
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📦 Stock Manager":
    render_stock_assistant()
    render_stitch_page("stock.html")

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 5: PAYMENTS & DUES
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "💰 Payments & Dues":
    render_stitch_page("payment.html")

# ══════════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════════
# PAGE 5.5: DAILY SUMMARY
# ═══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📊 Daily Summary":
    render_stitch_page("daily_summary.html")
# PAGE 5.6: KHATA LEDGER
# ═══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📒 Khata Ledger":
    render_stitch_page("khata-ledger.html")
# PAGE 6: AUDIT LOG
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📜 Audit Log":
    render_stitch_page("audit.html")

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 7: CONFIG & METRICS
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "⚙️ Config & Metrics":
    render_stitch_page("configure.html")

