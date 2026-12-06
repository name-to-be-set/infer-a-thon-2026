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
from utils.theme import load_css, get_theme, set_theme, render_theme_toggle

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


# ── Startup Animation Splash Screen (auto-advance when finished) ──────────────
@st.cache_data(show_spinner=False)
def get_animation_html() -> str:
    """Read and return the startup animation HTML (cached)."""
    _anim_path = _Path(__file__).parent / "startup" / "StartupAnimation.html"
    if _anim_path.exists():
        _anim_html = _anim_path.read_text(encoding="utf-8")
        # Auto-reload to the app after the 12.5s animation completes
        _auto_advance = """
        <script>
        setTimeout(function() {
            window.location.href = window.location.pathname + '?anim_done=1';
        }, 12500);
        </script>
        """
        _anim_html = _anim_html.replace("</body>", _auto_advance + "</body>")
        return _anim_html
    return ""


_anim_done = st.query_params.get("anim_done", None)

if not _anim_done:
    _anim_html = get_animation_html()
    if _anim_html:
        # Force the animation splash to fill the full desktop viewport — no scroll
        st.markdown(
            """
            <style>
            /* Hide Streamlit chrome during animation */
            #MainMenu, footer, header, .stDeployButton {visibility: hidden !important;}
            /* Force full-screen container — no scroll */
            .stApp {padding: 0 !important; margin: 0 !important; overflow: hidden !important;}
            section[data-testid="stVerticalBlock"] > div:first-child > div > div {
                max-width: none !important;
                width: 100vw !important;
                padding: 0 !important;
                margin: 0 !important;
                height: 100vh !important;
                overflow: hidden !important;
            }
            section[data-testid="stVerticalBlock"] > div:first-child {
                max-width: none !important;
                width: 100vw !important;
                padding: 0 !important;
                margin: 0 !important;
                height: 100vh !important;
                overflow: hidden !important;
            }
            div[data-testid="stVerticalBlock"] {padding: 0 !important; margin: 0 !important; overflow: hidden !important;}
            iframe {width: 100vw !important; height: 100vh !important; border: none !important; overflow: hidden !important;}
            /* Hide scrollbars on everything during animation */
            * {scrollbar-width: none !important;}
            ::-webkit-scrollbar {display: none !important;}
            </style>
            """,
            unsafe_allow_html=True,
        )
        st.components.v1.html(_anim_html, height=1000, scrolling=False)
        st.stop()
    # If animation file is missing, fall through to the app directly


# ── Sidebar ───────────────────────────────────────────────────────────────────
# Track current page and sidebar state in session state
if "page" not in st.session_state:
    st.session_state["page"] = "📥 Inbox / Simulator"
if "sidebar_collapsed" not in st.session_state:
    st.session_state["sidebar_collapsed"] = False

def _nav(label: str):
    if st.button(label, key=f"nav_{label}", use_container_width=True):
        st.session_state["page"] = label
        st.rerun()

with st.sidebar:
    # ── Sidebar toggle arrow ──
    if st.button("◀" if not st.session_state["sidebar_collapsed"] else "▶", key="sidebar_toggle", use_container_width=True):
        st.session_state["sidebar_collapsed"] = not st.session_state["sidebar_collapsed"]
        st.rerun()

    st.divider()

    # ── Brand (Image 2) ──
    st.markdown(
        """
        <div class="sd-brand">
          <div class="logo">📦</div>
          <div class="name"><b>Order Desk</b><span>WHATSAPP OPERATIONS</span></div>
        </div>
        <div class="sd-workspace">
          <div><div class="tag">Your workspace</div><div><b>Shop operations</b></div></div>
          <span class="tag">▾</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    render_theme_toggle()

    st.markdown('<div class="sd-section">WORKSPACE</div>', unsafe_allow_html=True)

    NAV = [
        ("📥 Inbox / Simulator", "Inbox / Simulator"),
        ("📋 Order Tracker", "Order Tracker"),
        ("📊 Daily Summary", "Daily Summary"),
        ("📒 Khata Ledger", "Khata Ledger"),
        ("✅ Approval Queue", "Approval Queue"),
        ("📦 Stock Manager", "Stock Manager"),
        ("💰 Payments & Dues", "Payments & Dues"),
        ("📜 Audit Log", "Audit Log"),
        ("⚙️ Config & Metrics", "Config & Metrics"),
    ]
    for label, _key in NAV:
        active = st.session_state["page"] == label
        btn_label = f"{'● ' if active else ''}{label}"
        if st.button(btn_label, key=f"nav_{_key}", use_container_width=True):
            st.session_state["page"] = label
            st.rerun()
        # inject active styling via a tiny inline mark after the button
        if active:
            _bg = "#D7F8E7" if get_theme() == "light" else "#304D40"
            _fg = "#003828" if get_theme() == "light" else "#85D7B5"
            st.markdown(
                f"<style>div[data-testid='stButton'] > button[key='nav_{_key}'] "
                f"{{background:{_bg} !important; color:{_fg} !important; font-weight:600 !important;}}</style>",
                unsafe_allow_html=True,
            )

    st.markdown(
        """
        <div class="sd-status">
          <div class="tag">WORKSPACE STATUS</div>
          <div class="nums">
            <div class="num"><div class="big" id="sd-orders">0</div><div class="lbl">Orders</div></div>
            <div class="num"><div class="big" id="sd-pending">0</div><div class="lbl">Pending</div></div>
          </div>
          <div class="stock"><span class="dot"></span> Stock OK</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.divider()

    # Quick stats (cached, fast fail)
    if not cached_api_alive():
        st.error("Backend not reachable. Run: `python -m uvicorn app.main:app --port 8000`")
        st.stop()

    orders = cached_get("/orders", {"limit": 200}, cache_key=st.session_state["cache_key"]) or []
    pending_approvals = cached_get("/approvals", cache_key=st.session_state["cache_key"]) or []
    stock_data = cached_get("/stock", cache_key=st.session_state["cache_key"]) or []

    # Update sidebar status numbers via DOM (best-effort)
    st.markdown(
        f"<script>document.getElementById('sd-orders').textContent = {len(orders)};"
        f"document.getElementById('sd-pending').textContent = {len(pending_approvals)};</script>",
        unsafe_allow_html=True,
    )

    low_stock = [s for s in stock_data if s.get("status") in ("low", "critical")]
    if low_stock:
        st.warning(f"⚠️ {len(low_stock)} low-stock SKUs")
    else:
        st.success("✅ Stock OK")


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

