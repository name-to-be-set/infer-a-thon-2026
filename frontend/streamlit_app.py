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
API = _os.environ.get("API_BASE_URL", "http://localhost:8000")

st.set_page_config(
    page_title="WhatsApp Order Desk",
    page_icon="🛒",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom theme: Order Desk (dark workspace + styled sidebar) ────────────────
st.markdown(
    """
<style>
/* ── Base / hide Streamlit chrome ────────────────────────────────────────── */
#MainMenu, footer, header, .stDeployButton {visibility: hidden !important;}
.stApp {
  background: #0B0C0B !important;
  color: #E7E9EA !important;
  font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
}

/* Top app bar (breadcrumb + simulation mode) */
.app-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 0 4px 0;
  margin-bottom: 6px;
}
.app-breadcrumb {
  font-size: 13px; color: #9CA3AF; display: flex; align-items: center; gap: 6px;
}
.app-breadcrumb b {color: #E7E9EA; font-weight: 500;}
.sim-badge {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 5px 10px; background: #FFF7E8; border-radius: 6px;
  font-size: 11px; font-weight: 500; color: #986112;
}
.sim-badge .dot {
  width: 8px; height: 12px; background: #B87518; border-radius: 2px;
}

/* ── Sidebar (Image 2) ────────────────────────────────────────────────────── */
section[data-testid="stSidebar"] {
  background: #F7F8F9 !important;
  border-right: 1px solid #E5E7EB !important;
}
section[data-testid="stSidebar"] > div {padding-top: 1rem !important;}
section[data-testid="stSidebar"] .stSidebarContent {padding-top: 0 !important;}

/* Sidebar brand */
.sd-brand {
  display: flex; align-items: center; gap: 10px;
  padding: 12px 16px 4px 16px;
}
.sd-brand .logo {
  width: 36px; height: 36px; background: #0E7D63; border-radius: 8px;
  display: flex; align-items: center; justify-content: center;
  font-size: 20px; color: #fff;
}
.sd-brand .name b {display: block; font-size: 18px; color: #111827; font-weight: 700; letter-spacing: -0.5px;}
.sd-brand .name span {display: block; font-size: 11px; color: #6B7280;}

/* Workspace dropdown */
.sd-workspace {
  background: #F3F4F6; border: 1px solid #E5E7EB; border-radius: 8px;
  padding: 8px 12px; margin: 8px 16px 0 16px; font-size: 13px; color: #374151;
  display: flex; align-items: center; justify-content: space-between;
}
.sd-workspace .tag {font-size: 10px; font-weight: 600; color: #6B7280; text-transform: uppercase; letter-spacing: 0.05em;}

/* Section label */
.sd-section {
  font-size: 11px; font-weight: 600; color: #9CA3AF; text-transform: uppercase;
  letter-spacing: 0.08em; margin: 20px 16px 8px 16px;
}

/* Nav items */
.sd-nav {margin: 0 16px;}
.sd-item {
  display: flex; align-items: center; gap: 12px;
  padding: 10px 12px; border-radius: 8px; font-size: 14px; color: #4B5563;
  text-decoration: none; margin-bottom: 4px; cursor: pointer;
}
.sd-item:hover {background: #E5E7EB; color: #111827;}
.sd-item.active {
  background: #D1FAE5; color: #065F46; font-weight: 600;
}
.sd-item .icon {width: 20px; text-align: center;}

/* Workspace status card */
.sd-status {
  margin: 24px 16px 16px 16px; padding: 16px; background: #F0FDF4;
  border: 1px solid #BBF7D0; border-radius: 10px;
}
.sd-status .tag {
  font-size: 10px; font-weight: 600; color: #6B7280; text-transform: uppercase;
  letter-spacing: 0.08em; margin-bottom: 10px;
}
.sd-status .nums {display: flex; gap: 32px; margin-bottom: 8px;}
.sd-status .num {text-align: center;}
.sd-status .num .big {font-size: 26px; font-weight: 700; color: #111827;}
.sd-status .num .lbl {font-size: 12px; color: #6B7280; margin-top: 2px;}
.sd-status .stock {
  display: flex; align-items: center; gap: 6px; font-size: 13px; color: #065F46; font-weight: 600;
}
.sd-status .stock .dot {width: 7px; height: 7px; background: #059669; border-radius: 50%;}

/* Force Streamlit radio to look like our nav (hide default) */
section[data-testid="stSidebar"] [data-testid="stSidebarNav"],
section[data-testid="stSidebar"] .stRadio,
section[data-testid="stSidebar"] div[role="radiogroup"] {display: none !important;}

/* Ensure sidebar is visible and has proper width */
section[data-testid="stSidebar"] {
  width: 280px !important;
  min-width: 280px !important;
  display: block !important;
  visibility: visible !important;
}
section[data-testid="stSidebar"] > div {
  width: 280px !important;
  min-width: 280px !important;
  padding: 0 !important;
}

/* ── Main content layout ─────────────────────────────────────────────────── */
.main-wrap {max-width: none !important; margin: 0 !important; padding: 0 16px 24px 16px; width: 100% !important;}
.block-container {padding-top: 1rem !important; max-width: none !important; width: 100% !important;}

/* ── Streamlit component overrides for dark theme ────────────────────────── */
.stTabs [data-baseweb="tab-list"] {background: transparent !important; gap: 8px;}
.stTabs [data-baseweb="tab"] {
  background: transparent !important; color: #6B7280 !important;
  border-radius: 6px !important; padding: 8px 16px !important;
  font-size: 13px !important; font-weight: 500 !important;
}
.stTabs [aria-selected="true"] {
  background: #D1FAE5 !important; color: #065F46 !important;
}
.streamlit-expanderHeader {
  background: #F3F4F6 !important; border: 1px solid #E5E7EB !important;
  border-radius: 8px !important; color: #111827 !important;
  font-weight: 600 !important; font-size: 14px !important;
}
.streamlit-expanderContent {
  border: 1px solid #E5E7EB !important; border-top: none !important;
  border-radius: 0 0 8px 8px !important;
}
.stDataFrame [data-testid="stTable"] th,
.stDataFrame thead th {
  background: #F7F9FA !important; color: #6B7280 !important;
  font-size: 11px !important; font-weight: 600 !important;
  text-transform: uppercase !important; letter-spacing: 0.05em !important;
}
.stAlert {background: #FFFFFF !important; border: 1px solid #E2E7EB !important; border-radius: 8px !important; color: #111827 !important;}
.stAlert > div {color: #111827 !important;}
.stSuccess {border-left: 4px solid #137D69 !important;}
.stError {border-left: 4px solid #D0021B !important;}
.stWarning {border-left: 4px solid #F5A623 !important;}
.stInfo {border-left: 4px solid #4A90D9 !important;}

/* Page heading */
.page-head {margin: 16px 0 24px 0;}
.page-head h1 {
  font-size: 28px; font-weight: 600; color: #E7E9EA; margin: 0 0 6px 0; letter-spacing: -0.5px;
}
.page-head p {font-size: 13px; color: #9CA3AF; margin: 0;}
.how-it-works {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 10px 14px; border: 1px solid #DFE4E9; border-radius: 8px;
  background: #fff; color: #374151; font-size: 12px; font-weight: 500;
  text-decoration: none; margin-top: 10px;
}

/* Metric cards */
.metrics {display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 24px;}
.metric {
  background: #FFFFFF; border: 1px solid #E5E9ED; border-radius: 10px;
  padding: 16px 18px; display: flex; gap: 12px; align-items: center;
}
.metric .icon {
  width: 38px; height: 38px; border-radius: 10px; background: #F0F6F3;
  display: flex; align-items: center; justify-content: center; flex-shrink: 0;
  color: #378B75; font-size: 16px;
}
.metric .detail {flex: 1; min-width: 0;}
.metric .label {font-size: 11px; font-weight: 500; color: #78838F; margin: 0 0 3px 0;}
.metric .value {font-size: 25px; font-weight: 600; color: #203D34; margin: 0 0 2px 0; line-height: 1;}
.metric .sub {font-size: 10px; color: #8A949D; margin: 0;}

/* Grid of content cards */
.content-grid {display: grid; grid-template-columns: 1.12fr 0.88fr; gap: 20px; margin-bottom: 24px;}
@media (max-width: 900px) {.content-grid {grid-template-columns: 1fr;}}

.card {
  background: #FFFFFF; border: 1px solid #E2E7EB; border-radius: 12px;
  padding: 22px; display: flex; flex-direction: column; gap: 18px;
}
.card-half {height: 100%;}
.card-head {display: flex; align-items: center; justify-content: space-between; gap: 8px;}
.card-head .title-group h3 {
  font-size: 16px; font-weight: 600; color: #20392F; margin: 0 0 3px 0;
}
.card-head .title-group p {font-size: 11px; color: #81909A; margin: 0;}
.badge {
  font-size: 10px; font-weight: 600; padding: 4px 9px; border-radius: 5px;
  color: #95651B; background: #FFF6E5;
}
.badge.wait {background: #F2F4F7; color: #7C8793;}

/* Form controls */
.input-wrap {display: flex; flex-direction: column; gap: 7px;}
.input-wrap label {font-size: 12px; font-weight: 500; color: #3C4C59; margin: 0;}
.stTextInput > div > div > input,
.stTextArea > div > div > textarea {
  background: #FFFFFF !important; border: 1px solid #DCE2E7 !important;
  border-radius: 7px !important; padding: 0 12px !important;
  height: 42px !important; font-size: 12px !important; color: #8B95A1 !important;
}
.stTextArea > div > div > textarea {height: 86px !important; padding: 12px 12px 0 12px !important; resize: none !important;}

/* Voice / attach row */
.controls-row {display: flex; gap: 10px; align-items: center;}
.ctrl-btn {
  display: flex; align-items: center; gap: 8px; padding: 10px 14px;
  background: #FFFFFF; border: 1px solid #DDE3E8; border-radius: 7px;
  font-size: 12px; font-weight: 500; color: #3B4A59; cursor: pointer;
  width: 129px;
}
.ctrl-btn.primary {
  background: #137D69; border: none; color: #FFFFFF; width: 137px;
}
.ctrl-btn.primary:hover {background: #0E6B58;}

/* Send actions row */
.send-actions {display: flex; align-items: center; gap: 12px;}
.send-actions .muted {
  font-size: 10px; color: #8C969F; flex: 1;
}

/* Demo section */
.demo {background: #FFFFFF; border: 1px solid #E2E7EB; border-radius: 12px; padding: 22px; margin-bottom: 24px;}
.demo-head {display: flex; align-items: center; gap: 8px; margin-bottom: 12px;}
.demo-head h4 {font-size: 13px; font-weight: 600; color: #34473F; margin: 0;}
.demo-head p {font-size: 11px; color: #84908F; margin: 0; margin-left: 6px;}
.demo-options {display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px;}
.demo-opt {
  display: flex; justify-content: space-between; align-items: center;
  padding: 10px 14px; background: #FFFFFF; border: 1px solid #DDE3E8;
  border-radius: 7px; font-size: 12px; font-weight: 500; color: #3B4A59;
  cursor: pointer;
}
.demo-opt:hover {border-color: #137D69; color: #137D69;}
.demo-opt .arr {font-size: 13px; color: #7D8D88;}
.demo-note {
  display: flex; align-items: center; gap: 8px; font-size: 10px; color: #7D8D88; margin-top: 4px;
}
.demo-note .info {color: #82918C;}

/* Pipeline empty state */
.pipe-empty {
  display: flex; flex-direction: column; align-items: center; gap: 8px;
  padding: 25px 24px; background: #F7FAF8; border-radius: 10px; text-align: center;
}
.pipe-empty .sym {
  width: 44px; height: 44px; background: #E8F2EC; border-radius: 12px;
  display: flex; align-items: center; justify-content: center; color: #31866C; font-size: 18px;
}
.pipe-empty h4 {font-size: 15px; font-weight: 600; color: #385247; margin: 0;}
.pipe-empty p {font-size: 11px; color: #7B8E84; margin: 0; line-height: 1.55;}

/* Pipeline stages */
.stages {display: flex; flex-direction: column; gap: 17px;}
.stage {display: flex; align-items: center; gap: 12px;}
.stage .num {
  width: 30px; height: 30px; border-radius: 8px; background: #F4F6F7;
  display: flex; align-items: center; justify-content: center;
  font-size: 10px; font-weight: 500; color: #89969C; flex-shrink: 0;
}
.stage .info {flex: 1;}
.stage .t {font-size: 12px; font-weight: 500; color: #576C61; margin: 0 0 1px 0;}
.stage .d {font-size: 10px; color: #89988F; margin: 0;}
.pipe-hint {font-size: 10px; color: #8B9891; margin-top: 20px;}

/* Payment simulator */
.pay-head {display: flex; align-items: center; gap: 10px; margin-bottom: 4px;}
.pay-head h3 {font-size: 16px; font-weight: 600; color: #20392F; margin: 0;}
.pay-head p {font-size: 11px; color: #81909A; margin: 0; margin-left: 6px;}
.pay-badge {
  font-size: 9px; font-weight: 600; padding: 4px 9px; border-radius: 5px;
  color: #95651B; background: #FFF6E5; margin-left: auto;
}
.pay-fields {display: flex; gap: 28px; margin-top: 8px;}
.pay-col {flex: 1; display: flex; flex-direction: column; gap: 14px;}
.pay-row {display: flex; gap: 14px; align-items: flex-start;}
.pay-half {flex: 1;}
.pay-screenshot {
  display: flex; align-items: center; gap: 10px; padding: 10px 12px;
  background: #FAFBFC; border: 1px solid #DDE3E8; border-radius: 7px;
}
.pay-actions {display: flex; gap: 10px; margin-top: 4px;}
.pay-notice {
  background: #FAF8F1; border-radius: 10px; padding: 20px;
  display: flex; flex-direction: column; gap: 14px;
}
.pay-notice .head {display: flex; align-items: center; gap: 8px;}
.pay-notice .head h4 {font-size: 13px; font-weight: 600; color: #71582B; margin: 0;}
.pay-notice p {font-size: 11px; color: #8A7958; margin: 0; line-height: 1.55;}
.pay-gateway {
  display: flex; justify-content: center; align-items: center; gap: 7px;
  padding: 10px 14px; background: #FFFFFF; border: 1px solid #DDE3E8;
  border-radius: 7px; font-size: 12px; font-weight: 500; color: #3B4A59;
  width: 308px; cursor: pointer;
}
.pay-gateway:hover {border-color: #137D69; color: #137D69;}

/* Recent orders */
.recent {background: #FFFFFF; border: 1px solid #E2E7EB; border-radius: 12px; padding: 22px;}
.recent-head {display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 20px;}
.recent-head .left h3 {font-size: 16px; font-weight: 600; color: #20392F; margin: 0;}
.recent-head .left p {font-size: 11px; color: #81909A; margin: 0;}
.track-btn {
  display: flex; align-items: center; gap: 7px; padding: 10px 14px;
  background: #FFFFFF; border: 1px solid #DDE3E8; border-radius: 7px;
  font-size: 12px; font-weight: 500; color: #3B4A59; cursor: pointer;
}
.track-btn:hover {border-color: #137D69; color: #137D69;}
.table-head {
  display: grid; grid-template-columns: repeat(5, 1fr); gap: 16px;
  padding: 10px 14px; background: #F7F9FA; border-radius: 5px;
  font-size: 9px; font-weight: 600; color: #8A959F; text-transform: uppercase;
  letter-spacing: 0.05em;
}
.empty-table {
  display: flex; justify-content: center; align-items: center; gap: 10px;
  padding: 24px 0 10px 0; font-size: 12px; color: #89978E;
}

/* Page footer */
.page-foot {
  display: flex; justify-content: space-between; align-items: flex-start;
  font-size: 10px; color: #96A29B; margin-top: 24px;
}

/* Override Streamlit button styling to match green accent */
.stButton > button {
  background: #137D69 !important; color: #FFFFFF !important;
  border: none !important; border-radius: 7px !important;
  padding: 10px 14px !important; font-size: 12px !important; font-weight: 500 !important;
  width: auto !important;
}
.stButton > button:hover {background: #0E6B58 !important;}
</style>
""",
    unsafe_allow_html=True,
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
import pathlib as _pathlib

_anim_done = st.query_params.get("anim_done", None)

if not _anim_done:
    _anim_path = _pathlib.Path(__file__).parent / "startup" / "StartupAnimation.html"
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
        # Force the animation splash to fill the full desktop viewport
        st.markdown(
            """
            <style>
            /* Full-screen animation container */
            section[data-testid="stVerticalBlock"] > div:first-child > div > div {
                max-width: none !important;
                width: 100vw !important;
                padding: 0 !important;
                margin: 0 !important;
            }
            section[data-testid="stVerticalBlock"] > div:first-child {
                max-width: none !important;
                width: 100vw !important;
                padding: 0 !important;
                margin: 0 !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        st.components.v1.html(_anim_html, height=900, scrolling=False)
        st.stop()
    # If animation file is missing, fall through to the app directly


# ── Sidebar ───────────────────────────────────────────────────────────────────
# Track current page in session state
if "page" not in st.session_state:
    st.session_state["page"] = "📥 Inbox / Simulator"

def _nav(label: str):
    if st.button(label, key=f"nav_{label}", use_container_width=True):
        st.session_state["page"] = label
        st.rerun()

with st.sidebar:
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
            st.markdown(
                f"<style>div[data-testid='stButton'] > button[key='nav_{_key}'] "
                "{background:#D1FAE5 !important; color:#065F46 !important; font-weight:600 !important;}</style>",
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
    # ── Topbar + page head (Image 1) ──
    st.markdown(
        """
        <div class="app-topbar">
          <div class="app-breadcrumb">Workspace <span>/</span> <b>Inbox / Simulator</b></div>
          <div class="sim-badge"><span class="dot"></span>Simulation mode</div>
        </div>
        <div class="page-head">
          <h1>Inbox / Simulator</h1>
          <p>Test a buyer message. Follow every step from conversation to order.</p>
          <a class="how-it-works" href="#">How it works <span>↗</span></a>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # ── Metric cards ──
    st.markdown('<div class="metrics">', unsafe_allow_html=True)
    m1, m2, m3 = st.columns(3)
    with m1:
        st.markdown(
            '<div class="metric"><div class="icon">📋</div>'
            '<div class="detail"><div class="label">Total orders</div>'
            f'<div class="value">{len(orders)}</div>'
            '<div class="sub">No orders created yet</div></div></div>',
            unsafe_allow_html=True,
        )
    with m2:
        st.markdown(
            '<div class="metric"><div class="icon">⏳</div>'
            '<div class="detail"><div class="label">Pending orders</div>'
            f'<div class="value">{len(pending_approvals)}</div>'
            '<div class="sub">Nothing awaiting action</div></div></div>',
            unsafe_allow_html=True,
        )
    with m3:
        inv_ok = not low_stock
        st.markdown(
            '<div class="metric"><div class="icon">📦</div>'
            '<div class="detail"><div class="label">Inventory status</div>'
            f'<div class="value" style="color:{"#137A62" if inv_ok else "#D0021B"}">'
            f'{"Stock OK" if inv_ok else "Low Stock"}</div>'
            '<div class="sub">Ready to receive orders</div></div></div>',
            unsafe_allow_html=True,
        )
    st.markdown('</div>', unsafe_allow_html=True)

    # ── Two-column content grid ──
    col_chat, col_pipeline = st.columns([1, 1])
    st.markdown('<div class="content-grid">', unsafe_allow_html=True)

    # Left card: Send a message
    st.markdown('<div class="card card-half">', unsafe_allow_html=True)
    with col_chat:
        st.subheader("Send a Message")
        with st.form("send_msg"):
            buyer_name = st.text_input("Buyer / Shop Name", placeholder="Sharma ji kirana")
            content = st.text_area(
                "Message Text",
                placeholder="Ask about a product or place an order...",
                height=100,
            )
            voice_col, attachment_col = st.columns(2)
            with voice_col:
                recorded_audio = st.audio_input("🎙️ Record voice")
            with attachment_col:
                uploaded_file = st.file_uploader(
                    "📎 Attach image, PDF, or audio",
                    type=[
                        "wav", "mp3", "m4a", "ogg", "opus", "aac", "3gp", "amr",
                        "jpg", "jpeg", "png", "webp", "bmp", "heic", "pdf",
                    ],
                )
            submitted = st.form_submit_button("📤 Send", use_container_width=True)

        st.caption(
            "Voice transcription uses OpenAI when OPENAI_API_KEY is configured; "
            "otherwise voice uses demo output. Image and PDF reading are demo-only."
        )

        if submitted:
            if recorded_audio and uploaded_file:
                st.error("Send a voice recording or one attachment at a time.")
            elif not (content or "").strip() and not recorded_audio and not uploaded_file:
                st.error("Enter a message, record your voice, or attach a file.")
            else:
                active_file = recorded_audio or uploaded_file
                form_data = {
                    "buyer_raw": buyer_name,
                    "msg_type": "voice" if recorded_audio else "text",
                    "content": content or "",
                }
                files = None
                if active_file:
                    files = {
                        "file": (
                            active_file.name,
                            active_file.getvalue(),
                            active_file.type or "application/octet-stream",
                        )
                    }

                with st.spinner("Sending..."):
                    resp, ok = api_post(
                        "/webhook/message", data=form_data, files=files
                    )

                if ok:
                    order_id = resp.get("order_id", "")
                    bust_cache()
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
            ("Case 1 — Hinglish order", "Sharma ji kirana", "text",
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
                    bust_cache()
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

    st.markdown('</div>', unsafe_allow_html=True)  # close left card

    st.markdown('<div class="card card-half">', unsafe_allow_html=True)  # right card
    with col_pipeline:
        @st.fragment(run_every=1)
        def render_pipeline():
            st.subheader("Pipeline View")
            last_id = st.session_state.get("last_order_id")
            if not last_id:
                st.info("Send a message on the left to see the pipeline here.")
                return

            st.caption(f"Tracking: `{last_id}`")
            detail = api_get(f"/orders/{last_id}")
            if not detail:
                st.info("Waiting for the backend...")
                return

            status = detail.get("status", "unknown")
            decision = detail.get("decision")
            st.markdown(
                f"**Status:** {status_badge(status)} "
                f"**Decision:** {DECISION_ICONS.get(decision, '?')} {decision or 'pending'}",
                unsafe_allow_html=True,
            )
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

            msg_out = detail.get("outbound_message")
            if msg_out:
                st.divider()
                st.markdown("**📤 Reply to Buyer:**")
                reply_text = msg_out.get("text", "")
                st.info(reply_text)
                language = detail.get("source_language", "en")
                language_tag = {
                    "hi": "hi-IN", "hi-en": "hi-IN", "bn": "bn-IN",
                }.get(language, "en-IN")
                safe_text = (
                    json.dumps(reply_text, ensure_ascii=False)
                    .replace("<", "\\u003c")
                    .replace(">", "\\u003e")
                    .replace("&", "\\u0026")
                )
                components.html(
                    f"""
                    <button id="speak-reply">🔊 Speak reply</button>
                    <script>
                    document.getElementById("speak-reply").onclick = () => {{
                      if (!window.speechSynthesis) return;
                      window.speechSynthesis.cancel();
                      const utterance = new SpeechSynthesisUtterance({safe_text});
                      utterance.lang = "{language_tag}";
                      window.speechSynthesis.speak(utterance);
                    }};
                    </script>
                    """,
                    height=42,
                )
                guard_v = msg_out.get("guard_verdict", "")
                guard_p = msg_out.get("guard_prob_unsafe", 0)
                guard_color = "🟢" if guard_v == "pass" else "🔴"
                st.caption(f"{guard_color} Guard: {guard_v} (unsafe prob: {guard_p:.2f})")
            elif status not in (
                "received", "reading", "extracting", "matching", "deciding",
            ):
                st.info("No reply was produced for this message.")

        render_pipeline()

    st.markdown('</div>', unsafe_allow_html=True)  # close right card
    st.markdown('</div>', unsafe_allow_html=True)  # close content-grid

    # ── Recent orders (full width card) ──
    st.markdown('<div class="card">', unsafe_allow_html=True)
    st.divider()
    st.subheader("Recent Orders")
    if orders:
        df = pd.DataFrame(orders[:15])
        for col in ["created_at", "updated_at"]:
            if col in df.columns:
                df[col] = pd.to_datetime(df[col]).dt.strftime("%d %b %H:%M")
        st.dataframe(df, use_container_width=True, hide_index=True)
    st.markdown('</div>', unsafe_allow_html=True)  # close recent orders card


# ══════════════════════════════════════════════════════════════════════════════
# PAGE 2: ORDER TRACKER
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📋 Order Tracker":
    st.markdown(
        """
        <div class="page-head">
          <h1>📋 Order Tracker</h1>
          <p>Track every order, its status, and delivery timeline.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown('<div class="card">', unsafe_allow_html=True)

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

                    # Invoice / chalan download
                    st.divider()
                    inv_key = f"inv_pdf_{order['id']}"
                    if st.button("📄 Generate Invoice PDF", key=f"inv_btn_{order['id']}"):
                        try:
                            r = requests.get(f"{API}/api/invoice/{order['id']}", timeout=10)
                            if r.ok:
                                st.session_state[inv_key] = r.content
                            else:
                                st.error("Could not generate invoice.")
                        except Exception as e:
                            st.error(str(e))
                    if inv_key in st.session_state:
                        st.download_button(
                            "⬇️ Download Invoice",
                            data=st.session_state[inv_key],
                            file_name=f"invoice_{order['id']}.pdf",
                            mime="application/pdf",
                            key=f"inv_dl_{order['id']}",
                        )

                    # Delivery timeline: requested -> picked_up -> delivered
                    st.divider()
                    st.markdown("**🚚 Delivery**")
                    delivery = api_get(f"/api/delivery/{order['id']}") or {}
                    d_status = delivery.get("status")
                    d_partner = delivery.get("partner")
                    timeline = ["requested", "picked_up", "delivered"]
                    labels = {"requested": "Requested", "picked_up": "Picked Up", "delivered": "Delivered"}
                    icons = {"requested": "📦", "picked_up": "🚚", "delivered": "✅"}
                    t_cols = st.columns(3)
                    for i, stage in enumerate(timeline):
                        active = d_status == stage
                        t_cols[i].markdown(
                            f"{icons[stage]} {labels[stage]}"
                            + ("  ← current" if active else "")
                        )
                    if d_partner:
                        st.caption(f"Partner: {d_partner}")
                    cur_idx = timeline.index(d_status) if d_status in timeline else -1
                    if cur_idx >= 0 and cur_idx < len(timeline) - 1:
                        next_stage = timeline[cur_idx + 1]
                        if st.button(f"Mark {labels[next_stage]}", key=f"del_next_{order['id']}"):
                            try:
                                r = api_post(
                                    f"/api/delivery/{order['id']}/status",
                                    params={"status": next_stage},
                                )
                                if r[1]:
                                    st.success(f"Delivery marked {labels[next_stage]}.")
                                    bust_cache()
                                    st.rerun()
                                else:
                                    st.error(str(r[0].get("detail", r[0])))
                            except Exception as e:
                                st.error(str(e))
                    elif d_status == "delivered":
                        st.success("Delivered.")
                    elif not delivery:
                        st.caption("No delivery assigned yet.")

    st.markdown('</div>', unsafe_allow_html=True)  # close card

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 3: APPROVAL QUEUE
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "✅ Approval Queue":
    st.markdown(
        """
        <div class="page-head">
          <h1>✅ Approval Queue</h1>
          <p>Every order that commits money waits here for your decision.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown('<div class="card">', unsafe_allow_html=True)

    queue = api_get("/approvals") or []

    if not queue:
        st.success("🎉 No orders pending approval.")
    else:
        st.info(f"**{len(queue)} order(s) waiting for approval.**")

        for order in queue:
            oid = order.get("order_id", "?")
            buyer = order.get("buyer", "Unknown")
            decision = order.get("decision") or "?"
            total = order.get("total_value") or 0
            reasons = order.get("reasons") or []

            with st.container():
                st.markdown(f"---")
                col_info, col_actions = st.columns([3, 1])

                with col_info:
                    st.markdown(f"### {DECISION_ICONS.get(decision, '?')} {oid}")
                    st.markdown(f"**Buyer:** {buyer}  |  **Decision:** {decision}  |  **Value:** Rs. {total:.0f}")
                    for r in (reasons or []):
                        if not r:
                            continue
                        if "HOLD" in decision or "overdue" in str(r).lower() or "credit" in str(r).lower():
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


    st.markdown('</div>', unsafe_allow_html=True)  # close card
# ══════════════════════════════════════════════════════════════════════════════
# PAGE 4: STOCK MANAGER
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📦 Stock Manager":
    st.markdown(
        """
        <div class="page-head">
          <h1>📦 Stock Manager</h1>
          <p>Real-time stock levels, restocking, and movement history.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_live, tab_restock, tab_history = st.tabs(["📊 Live Stock", "➕ Add Restock", "📜 History"])

    with tab_live:
        st.markdown('<div class="card">', unsafe_allow_html=True)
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

        st.markdown('</div>', unsafe_allow_html=True)  # close tab_live card
    with tab_restock:
        st.markdown('<div class="card">', unsafe_allow_html=True)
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

        st.markdown('</div>', unsafe_allow_html=True)  # close tab_restock card
    with tab_history:
        st.markdown('<div class="card">', unsafe_allow_html=True)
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

        st.markdown('</div>', unsafe_allow_html=True)  # close tab_history card

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 5: PAYMENTS & DUES
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "💰 Payments & Dues":
    st.markdown(
        """
        <div class="page-head">
          <h1>💰 Payments & Dues</h1>
          <p>Customer ledger, overdue alerts, and payment tracking.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown('<div class="card">', unsafe_allow_html=True)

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
        pending_found = False
        for c in customers:
            for p in api_get(f"/customers/{c['id']}/payments") or []:
                if p.get("status") == "pending":
                    pending_found = True
                    pid = p.get("id")
                    with st.container():
                        st.markdown("---")
                        col_info, col_img, col_actions = st.columns([2, 1, 1])
                        with col_info:
                            st.markdown(f"**Customer:** {c['name']}")
                            st.markdown(f"**Order:** `{p.get('order_id') or '—'}`")
                            st.markdown(f"**Amount:** Rs. {p.get('amount', 0):.0f}")
                            st.markdown(f"**UPI Ref:** {p.get('reference') or '—'}")
                            if p.get("notes"):
                                st.markdown(f"**Notes:** {p['notes']}")
                        with col_img:
                            st.markdown("**Screenshot:**")
                            proof = p.get("proof_image")
                            if proof:
                                img_path = f"uploads/{proof}"
                                import os as _os
                                if _os.path.exists(img_path):
                                    st.image(img_path, caption=f"Payment proof #{pid}", use_container_width=True)
                                else:
                                    st.caption("Image file not found on server.")
                            else:
                                st.caption("No screenshot uploaded.")
                        with col_actions:
                            owner = st.text_input("Your Name", value="Owner", key=f"pay_owner_{pid}")
                            col_a, col_r = st.columns(2)
                            if col_a.button("✅ Approve", key=f"pay_approve_{pid}", use_container_width=True):
                                resp, ok = api_post(
                                    f"/webhook/payment",
                                    params={
                                        "order_id": p.get("order_id"),
                                        "amount": p.get("amount"),
                                        "reference": p.get("reference"),
                                        "status": "success",
                                    },
                                )
                                if ok:
                                    st.success(f"Payment #{pid} verified via webhook.")
                                    bust_cache()
                                    st.rerun()
                                else:
                                    st.error(str(resp.get("detail", resp)))
                            if col_r.button("❌ Reject", key=f"pay_reject_{pid}", use_container_width=True):
                                resp, ok = api_post(
                                    f"/webhook/payment",
                                    params={
                                        "order_id": p.get("order_id"),
                                        "amount": p.get("amount"),
                                        "reference": p.get("reference"),
                                        "status": "rejected",
                                    },
                                )
                                if ok:
                                    st.warning(f"Payment #{pid} rejected.")
                                    bust_cache()
                                    st.rerun()
                                else:
                                    st.error(str(resp.get("detail", resp)))
        if not pending_found:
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

    st.markdown('</div>', unsafe_allow_html=True)  # close card

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 5.5: DAILY SUMMARY
# ==============================================================================
elif st.session_state["page"] == "📊 Daily Summary":
    summary = cached_get("/api/daily-summary", cache_key=st.session_state["cache_key"])
    customers = cached_get("/customers", cache_key=st.session_state["cache_key"]) or []

    if not summary:
        st.error("Could not load daily summary. Is the API running?")
    else:
        # Build khata table rows from live customer data
        khata_rows = ""
        for c in customers:
            name = c.get("name", "Unknown shop")
            outstanding = float(c.get("outstanding", 0))
            overdue = float(c.get("overdue_amount", 0))
            overdue_days = int(c.get("overdue_days", 0))
            if overdue_days > 0:
                badge = (
                    '<span class="inline-flex items-center px-2.5 py-0.5 rounded-full '
                    'bg-warning-container text-on-warning-container font-body text-label-md">'
                    f"Overdue · {overdue_days}d</span>"
                )
                overdue_cell = (
                    f'<span class="font-body text-body-md text-warning tabular-nums">'
                    f"Rs. {overdue:,.0f}</span>"
                )
            else:
                badge = (
                    '<span class="inline-flex items-center px-2.5 py-0.5 rounded-full '
                    'bg-success-container text-on-success-container font-body text-label-md">'
                    "Within terms</span>"
                )
                overdue_cell = (
                    '<span class="font-body text-body-md text-[#E0E3DF]-variant tabular-nums">'
                    "Rs. 0</span>"
                )
            khata_rows += (
                '<tr class="hover:bg-[#101412]-container-low transition-colors '
                'duration-state-change ease-state-change">'
                f'<td class="px-4 py-3"><span class="font-body text-body-md text-[#E0E3DF]">{name}</span></td>'
                f'<td class="px-4 py-3">{badge}</td>'
                f'<td class="px-4 py-3 text-right"><span class="font-body text-body-md text-[#E0E3DF] tabular-nums">Rs. {outstanding:,.0f}</span></td>'
                f'<td class="px-4 py-3 text-right">{overdue_cell}</td>'
                "</tr>"
            )
        if not khata_rows:
            khata_rows = (
                '<tr><td class="px-4 py-3 text-center text-[#E0E3DF]-variant" colspan="4">'
                "No customer data available.</td></tr>"
            )

        date_label = str(summary.get("date", "—"))

        html = """<!DOCTYPE html><html lang="en"><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Daily Summary — Order Desk</title>
<script src="https://cdn.tailwindcss.com?plugins=forms,container-queries"></script>
<link href="https://fonts.googleapis.com/css2?family=Alata&family=Instrument+Sans:wght@400;500;600;700&family=Source+Code+Pro:wght@400;500;600&display=swap" rel="stylesheet">
<link href="https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:wght,FILL@100..700,0..1&display=block" rel="stylesheet">
<style>.material-symbols-outlined{display:inline-block;width:1em;height:1em;line-height:1!important;box-sizing:content-box;overflow:hidden;white-space:nowrap;direction:ltr;vertical-align:middle;}</style>
</head>
<body class="bg-[#101412] text-[#E0E3DF] font-body antialiased">
  <div class="min-h-screen flex flex-col lg:flex-row bg-[#101412]">
    <!-- Sidebar (Shell Parity) -->
    <aside class="w-full lg:w-64 shrink-0 lg:min-h-screen bg-[#101412]-container-lowest border-b lg:border-b-0 lg:border-r border-[#88938D] flex flex-col justify-between p-gutter-md gap-gutter-lg">
      <div class="flex flex-col gap-gutter-lg">
        <div class="flex items-center gap-gutter-sm px-gutter-xs">
          <div class="w-9 h-9 rounded bg-[#85D7B5] text-[#003828] flex items-center justify-center shrink-0">
            <span class="material-symbols-outlined text-title-lg" aria-hidden="true">storefront</span>
          </div>
          <div class="flex flex-col">
            <span class="font-headline text-title-md text-[#E0E3DF]">Order Desk</span>
            <span class="font-body text-label-sm text-[#E0E3DF]-variant uppercase tracking-wider">WhatsApp Operations</span>
          </div>
        </div>
        <div class="rounded bg-[#101412]-container-low border border-[#88938D] px-3 py-2.5 flex items-center justify-between gap-gutter-sm">
          <div class="flex flex-col">
            <span class="font-body text-label-sm text-[#E0E3DF]-variant">Your workspace</span>
            <span class="font-body text-label-lg text-[#E0E3DF]">Shop operations</span>
          </div>
          <span class="material-symbols-outlined text-title-md text-[#E0E3DF]-variant" aria-hidden="true">expand_more</span>
        </div>
        <nav aria-label="Workspace navigation" class="flex flex-col gap-gutter-xs">
          <span class="px-3 pb-gutter-xs font-body text-label-sm text-[#E0E3DF]-variant uppercase tracking-wider">Workspace</span>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">inbox</span>
            <span class="font-body text-body-md">Inbox / Simulator</span>
          </a>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">receipt_long</span>
            <span class="font-body text-body-md">Order Tracker</span>
          </a>
          <a href="#" aria-current="page" class="flex items-center gap-gutter-sm px-3 py-2 rounded bg-[#304D40] text-[#9CBCAD] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">bar_chart</span>
            <span class="font-body text-label-lg">Daily Summary</span>
          </a>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">account_balance_wallet</span>
            <span class="font-body text-body-md">Khata Ledger</span>
          </a>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">check_circle</span>
            <span class="font-body text-body-md">Approval Queue</span>
          </a>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">inventory_2</span>
            <span class="font-body text-body-md">Stock Manager</span>
          </a>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">payments</span>
            <span class="font-body text-body-md">Payments &amp; Dues</span>
          </a>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">history</span>
            <span class="font-body text-body-md">Audit Log</span>
          </a>
          <a href="#" class="flex items-center gap-gutter-sm px-3 py-2 rounded text-[#E0E3DF]-variant hover:bg-[#101412]-container-low hover:text-[#E0E3DF] transition-colors">
            <span class="material-symbols-outlined text-title-md" aria-hidden="true">tune</span>
            <span class="font-body text-body-md">Config &amp; Metrics</span>
          </a>
        </nav>
        <div class="rounded-md bg-[#101412]-container-low border border-[#88938D] p-gutter-md flex flex-col gap-gutter-sm">
          <span class="font-body text-label-sm text-[#E0E3DF]-variant uppercase tracking-wider">Workspace status</span>
          <div class="grid grid-cols-2 gap-gutter-sm">
            <div class="flex flex-col">
              <span class="font-headline text-headline-md text-[#E0E3DF] tabular-nums">[[ORDERS_TODAY]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Orders</span>
            </div>
            <div class="flex flex-col">
              <span class="font-headline text-headline-md text-[#E0E3DF] tabular-nums">[[PENDING_COUNT]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Pending</span>
            </div>
          </div>
          <div class="flex items-center gap-gutter-xs pt-gutter-xs border-t border-[#88938D]">
            <span class="w-2 h-2 rounded-full bg-success shrink-0" aria-hidden="true"></span>
            <span class="font-body text-label-md text-[#E0E3DF]">Stock OK</span>
          </div>
        </div>
      </div>
      <div class="pt-gutter-md border-t border-[#88938D] flex flex-col gap-gutter-xs">
        <span class="font-body text-label-md text-[#E0E3DF]">Order Desk</span>
        <span class="font-body text-body-sm text-[#E0E3DF]-variant">A clearer way to manage orders.</span>
      </div>
    </aside>

    <!-- Main Workspace Column -->
    <div class="flex-1 min-w-0 flex flex-col">
      <header class="h-14 border-b border-[#88938D] bg-[#101412]-container-lowest px-gutter-lg flex items-center justify-between gap-gutter-md">
        <div class="flex items-center gap-gutter-sm">
          <span class="font-body text-body-sm text-[#E0E3DF]-variant">Workspace</span>
          <span class="font-body text-body-sm text-[#E0E3DF]-variant">/</span>
          <span class="font-body text-label-lg text-[#E0E3DF]">Daily Summary</span>
        </div>
        <span class="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-warning-container text-on-warning-container">
          <span class="w-1.5 h-1.5 rounded-full bg-warning" aria-hidden="true"></span>
          <span class="font-body text-label-md">Simulation mode</span>
        </span>
      </header>

      <main class="flex-1 p-gutter-lg lg:p-gutter-xl max-w-7xl w-full mx-auto flex flex-col gap-gutter-lg">
        <!-- Page Heading -->
        <section class="flex flex-col sm:flex-row sm:items-center justify-between gap-gutter-md">
          <div class="flex flex-col gap-gutter-xs">
            <h1 class="font-headline text-display-lg-mobile lg:text-display-lg text-[#E0E3DF] text-balance">Daily Summary</h1>
            <p class="font-body text-body-md text-[#E0E3DF]-variant text-pretty">Today&#39;s business snapshot across orders, money received, khata outstanding, and stock health.</p>
          </div>
          <div class="flex items-center gap-gutter-sm shrink-0">
            <span class="inline-flex items-center gap-gutter-xs px-3 py-2 rounded bg-[#101412]-container-lowest border border-[#88938D]">
              <span class="material-symbols-outlined text-title-md text-[#E0E3DF]-variant" aria-hidden="true">calendar_today</span>
              <span class="font-mono text-mono-sm text-[#E0E3DF] tabular-nums">[[DATE]]</span>
            </span>
          </div>
        </section>

        <!-- Illustrated Snapshot Banner -->
        <section class="bg-[#101412]-container-lowest border border-[#88938D] rounded-md overflow-hidden grid grid-cols-1 lg:grid-cols-12 items-center">
          <div class="lg:col-span-7 p-gutter-lg flex flex-col gap-gutter-md">
            <div class="flex items-center gap-gutter-sm">
              <span class="inline-flex items-center gap-gutter-xs px-3 py-1 rounded-full bg-success-container text-on-success-container">
                <span class="material-symbols-outlined text-title-md" aria-hidden="true">check_circle</span>
                <span class="font-body text-label-md">No low-stock items today</span>
              </span>
            </div>
            <div class="flex flex-col gap-gutter-xs">
              <h2 class="font-headline text-headline-md text-[#E0E3DF]">Shop operations are clear and stocked</h2>
              <p class="font-body text-body-md text-[#E0E3DF]-variant max-w-prose text-pretty">All inventory SKUs are above reorder levels. Focus today on following up [[OVERDUE_LABEL]] in overdue khata balances.</p>
            </div>
          </div>
          <div class="lg:col-span-5 bg-[#101412]-container-low p-gutter-md flex items-center justify-center border-t lg:border-t-0 lg:border-l border-[#88938D]">
            <img src="https://lh3.googleusercontent.com/aida/ALJJyrDyj8VyQcx_c5X7pKspI1L959Tw4t2H72frS_YKzQCsRBltq2JvFjcewDDnHH2kALWu2KO0Yz-8G1B06hvk1GZ-Xmg-aotHrKDBYeGZdHRxLIPVKEwE56J7LOxS6x2EOMSPP5SuV2j7wLO3DCSypkjjhX6O_q7x__hDSRgxXR8k4ZiwHRepAjfTDwOexXptJWVelpXPT-bHtwENT0AuetmZOZPSAbYjLGyoSnexSXXRGigqxZRtimKXe36VbG0" alt="Daily business ledger and inventory illustration" class="w-full h-40 object-cover rounded">
          </div>
        </section>

        <!-- 6-Metric Grid -->
        <section aria-label="Daily business metrics" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-gutter-lg items-stretch">
          <article class="h-full bg-[#101412]-container-lowest border border-[#88938D] rounded-md p-gutter-lg flex items-start justify-between gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Orders Today</span>
              <span class="font-headline text-headline-lg text-[#E0E3DF] tabular-nums">[[ORDERS_TODAY]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Awaiting today&#39;s first order</span>
            </div>
            <span class="inline-flex items-center justify-center w-10 h-10 rounded bg-[#304D40] text-[#9CBCAD] shrink-0">
              <span class="material-symbols-outlined text-title-lg" aria-hidden="true">shopping_bag</span>
            </span>
          </article>
          <article class="h-full bg-[#101412]-container-lowest border border-[#88938D] rounded-md p-gutter-lg flex items-start justify-between gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Order Value</span>
              <span class="font-headline text-headline-lg text-[#E0E3DF] tabular-nums">[[ORDER_VALUE]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Gross confirmed value</span>
            </div>
            <span class="inline-flex items-center justify-center w-10 h-10 rounded bg-[#101412]-container-low text-[#E0E3DF]-variant shrink-0">
              <span class="material-symbols-outlined text-title-lg" aria-hidden="true">currency_rupee</span>
            </span>
          </article>
          <article class="h-full bg-[#101412]-container-lowest border border-[#88938D] rounded-md p-gutter-lg flex items-start justify-between gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Money Received</span>
              <span class="font-headline text-headline-lg text-[#E0E3DF] tabular-nums">[[MONEY_RECEIVED]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Verified UPI &amp; cash</span>
            </div>
            <span class="inline-flex items-center justify-center w-10 h-10 rounded bg-success-container text-on-success-container shrink-0">
              <span class="material-symbols-outlined text-title-lg" aria-hidden="true">payments</span>
            </span>
          </article>
          <article class="h-full bg-[#101412]-container-lowest border border-[#88938D] rounded-md p-gutter-lg flex items-start justify-between gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Khata Outstanding</span>
              <span class="font-headline text-headline-lg text-[#E0E3DF] tabular-nums">[[KHATA_OUTSTANDING]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Across active buyer accounts</span>
            </div>
            <span class="inline-flex items-center justify-center w-10 h-10 rounded bg-[#101412]-container-low text-[#E0E3DF]-variant shrink-0">
              <span class="material-symbols-outlined text-title-lg" aria-hidden="true">account_balance_wallet</span>
            </span>
          </article>
          <article class="h-full bg-[#101412]-container-lowest border border-[#88938D] rounded-md p-gutter-lg flex items-start justify-between gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Overdue Amount</span>
              <span class="font-headline text-headline-lg text-warning tabular-nums">[[OVERDUE_AMOUNT]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Past due date — follow up</span>
            </div>
            <span class="inline-flex items-center justify-center w-10 h-10 rounded bg-warning-container text-on-warning-container shrink-0">
              <span class="material-symbols-outlined text-title-lg" aria-hidden="true">notification_important</span>
            </span>
          </article>
          <article class="h-full bg-[#101412]-container-lowest border border-[#88938D] rounded-md p-gutter-lg flex items-start justify-between gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">Low-Stock SKUs</span>
              <span class="font-headline text-headline-lg text-[#85D7B5] tabular-nums">[[LOW_STOCK_COUNT]]</span>
              <span class="font-body text-body-sm text-[#E0E3DF]-variant">All items above reorder threshold</span>
            </div>
            <span class="inline-flex items-center justify-center w-10 h-10 rounded bg-success-container text-on-success-container shrink-0">
              <span class="material-symbols-outlined text-title-lg" aria-hidden="true">inventory_2</span>
            </span>
          </article>
        </section>

        <!-- Khata & Overdue Highlights Table -->
        <section class="bg-[#101412]-container-lowest border border-[#88938D] rounded-md p-gutter-lg flex flex-col gap-gutter-md">
          <header class="flex flex-wrap items-center justify-between gap-gutter-md">
            <div class="flex flex-col gap-gutter-xs">
              <h2 class="font-body text-title-lg text-[#E0E3DF]">Khata &amp; overdue highlights</h2>
              <p class="font-body text-body-sm text-[#E0E3DF]-variant">Accounts contributing to today&#39;s outstanding balance.</p>
            </div>
            <button class="inline-flex items-center justify-center gap-gutter-sm px-gutter-md py-2 rounded bg-[#101412]-container-lowest text-[#E0E3DF] border border-[#88938D] hover:bg-[#101412]-container-low transition-colors">
              <span class="font-body text-label-lg">Open Khata Ledger</span>
              <span class="material-symbols-outlined text-title-md text-[#E0E3DF]-variant" aria-hidden="true">arrow_forward</span>
            </button>
          </header>
          <div class="w-full overflow-x-auto rounded border border-[#88938D] bg-[#101412]-container-lowest">
            <table class="w-full text-left border-collapse">
              <thead class="bg-[#101412]-container-low border-b border-[#88938D]">
                <tr>
                  <th scope="col" class="px-4 py-3 text-[#E0E3DF]-variant"><span class="font-body text-label-sm uppercase tracking-wider">Buyer / Shop</span></th>
                  <th scope="col" class="px-4 py-3 text-[#E0E3DF]-variant"><span class="font-body text-label-sm uppercase tracking-wider">Due Status</span></th>
                  <th scope="col" class="px-4 py-3 text-right text-[#E0E3DF]-variant"><span class="font-body text-label-sm uppercase tracking-wider">Outstanding</span></th>
                  <th scope="col" class="px-4 py-3 text-right text-[#E0E3DF]-variant"><span class="font-body text-label-sm uppercase tracking-wider">Overdue</span></th>
                </tr>
              </thead>
              <tbody class="divide-y divide-[#88938D]">
                [[KHATA_ROWS]]
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  </div>
</body></html>"""

        # Inject live data into the HTML template
        html = html.replace("[[DATE]]", date_label)
        html = html.replace("[[ORDERS_TODAY]]", str(summary.get("orders", 0)))
        html = html.replace("[[PENDING_COUNT]]", str(len(customers)))
        html = html.replace("[[ORDER_VALUE]]", f"Rs. {float(summary.get('order_value', 0) or 0):,.0f}")
        html = html.replace("[[MONEY_RECEIVED]]", f"Rs. {float(summary.get('money_received', 0) or 0):,.0f}")
        html = html.replace("[[KHATA_OUTSTANDING]]", f"Rs. {float(summary.get('khata_outstanding', 0) or 0):,.0f}")
        html = html.replace("[[OVERDUE_AMOUNT]]", f"Rs. {float(summary.get('overdue_amount', 0) or 0):,.0f}")
        html = html.replace("[[LOW_STOCK_COUNT]]", str(summary.get("low_stock_count", 0)))
        overdue_val = float(summary.get("overdue_amount", 0) or 0)
        html = html.replace("[[OVERDUE_LABEL]]", f"Rs. {overdue_val:,.0f}")
        html = html.replace("[[KHATA_ROWS]]", khata_rows)

        components.html(html, height=1600, scrolling=True)

# PAGE 5.6: KHATA LEDGER
# ═══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📒 Khata Ledger":
    st.markdown(
        """
        <div class="page-head">
          <h1>📒 Khata Ledger</h1>
          <p>Per-customer balance, payment history, overdue days, and due dates.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown('<div class="card">', unsafe_allow_html=True)

    customers = cached_get("/customers", cache_key=st.session_state["cache_key"]) or []

    if not customers:
        st.info("No customers found.")
    else:
        # Summary metrics as cards
        total_outstanding = sum(float(c.get("outstanding", 0)) for c in customers)
        total_overdue = sum(float(c.get("overdue_amount", 0)) for c in customers)
        overdue_customers = [c for c in customers if c.get("overdue_days", 0) > 0]
        at_limit = [c for c in customers if float(c.get("available_credit", 0)) < 500]

        st.markdown('<div class="metrics">', unsafe_allow_html=True)
        m1, m2, m3, m4 = st.columns(4)
        with m1:
            st.markdown(
                '<div class="metric"><div class="icon">💰</div>'
                f'<div class="detail"><div class="label">Total Khata Outstanding</div>'
                f'<div class="value">Rs. {total_outstanding:.0f}</div></div></div>',
                unsafe_allow_html=True,
            )
        with m2:
            st.markdown(
                '<div class="metric"><div class="icon">⚠️</div>'
                f'<div class="detail"><div class="label">Overdue Amount</div>'
                f'<div class="value">Rs. {total_overdue:.0f}</div></div></div>',
                unsafe_allow_html=True,
            )
        with m3:
            st.markdown(
                '<div class="metric"><div class="icon">👥</div>'
                f'<div class="detail"><div class="label">Customers Overdue</div>'
                f'<div class="value">{len(overdue_customers)}</div></div></div>',
                unsafe_allow_html=True,
            )
        with m4:
            st.markdown(
                '<div class="metric"><div class="icon">📉</div>'
                f'<div class="detail"><div class="label">Near Credit Limit</div>'
                f'<div class="value">{len(at_limit)}</div></div></div>',
                unsafe_allow_html=True,
            )
        st.markdown('</div>', unsafe_allow_html=True)

        st.divider()

        # Customer list with balance
        st.subheader("Customer Balances")
        for cust in customers:
            cid = cust["id"]
            name = cust["name"]
            outstanding = float(cust.get("outstanding", 0))
            credit_limit = float(cust.get("credit_limit", 0))
            available = float(cust.get("available_credit", 0))
            overdue_days = int(cust.get("overdue_days", 0))
            overdue_amount = float(cust.get("overdue_amount", 0))
            language = cust.get("language", "hi-en")

            with st.container():
                st.markdown("---")
                col_info, col_balance, col_actions = st.columns([3, 2, 2])

                with col_info:
                    overdue_badge = ""
                    if overdue_days > 0:
                        overdue_badge = f" ⚠️ Overdue {overdue_days}d"
                    elif available < 500:
                        overdue_badge = " ⚠️ Near limit"
                    st.markdown(
                        f"**{name}** (`{cid}`){overdue_badge}"
                    )
                    st.caption(
                        f"Credit: Rs. {credit_limit:.0f} | "
                        f"Available: Rs. {available:.0f} | "
                        f"Language: {language}"
                    )

                with col_balance:
                    st.metric("Outstanding", f"Rs. {outstanding:.0f}")
                    if overdue_amount > 0:
                        st.error(f"Overdue: Rs. {overdue_amount:.0f}")

                with col_actions:
                    if st.button(f"View History", key=f"khata_hist_{cid}"):
                        st.session_state[f"khata_view_{cid}"] = True
                    if st.button(f"Send Reminder", key=f"khata_remind_{cid}"):
                        st.session_state[f"khata_remind_{cid}"] = True

                # Expanded history
                if st.session_state.get(f"khata_view_{cid}", False):
                    with st.expander(f"Payment History — {name}", expanded=True):
                        payments = cached_get(f"/payments/{cid}", cache_key=st.session_state["cache_key"]) or []
                        if payments:
                            df_pay = pd.DataFrame(payments)
                            for col in ["date", "due_date"]:
                                if col in df_pay.columns:
                                    df_pay[col] = pd.to_datetime(df_pay[col], errors="coerce").dt.strftime("%d %b %Y")
                            display_cols = ["date", "amount", "mode", "status", "reference"]
                            display_cols = [c for c in display_cols if c in df_pay.columns]
                            st.dataframe(df_pay[display_cols], use_container_width=True, hide_index=True)
                        else:
                            st.info("No payment history.")

                # Reminder action
                if st.session_state.get(f"khata_remind_{cid}", False):
                    with st.expander(f"Send Payment Reminder — {name}", expanded=True):
                        st.info(
                            f"Reminder will be sent to {name} (Rs. {outstanding:.0f} outstanding). "
                            f"Message composed in {language}."
                        )
                        reminder_text = st.text_area(
                            "Reminder message",
                            value=f"Namaste {name}, aapka khata balance Rs. {outstanding:.0f} baki hai. "
                                f"Kripya jaldi clearen.",
                            key=f"remind_text_{cid}"
                        )
                        col_s, col_c = st.columns(2)
                        if col_s.button("Send", key=f"send_remind_{cid}"):
                            st.success(f"Reminder sent to {name}.")
                            st.session_state[f"khata_remind_{cid}"] = False
                            st.rerun()
                        if col_c.button("Cancel", key=f"cancel_remind_{cid}"):
                            st.session_state[f"khata_remind_{cid}"] = False
                            st.rerun()

    st.markdown('</div>', unsafe_allow_html=True)  # close card
# PAGE 6: AUDIT LOG
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "📜 Audit Log":
    st.markdown(
        """
        <div class="page-head">
          <h1>📜 Audit Log</h1>
          <p>Every pipeline step, every AI call, every approval — permanently recorded.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown('<div class="card">', unsafe_allow_html=True)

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

    st.markdown('</div>', unsafe_allow_html=True)  # close card

# ══════════════════════════════════════════════════════════════════════════════
# PAGE 7: CONFIG & METRICS
# ══════════════════════════════════════════════════════════════════════════════
elif st.session_state["page"] == "⚙️ Config & Metrics":
    st.markdown(
        """
        <div class="page-head">
          <h1>⚙️ Config & Metrics</h1>
          <p>Thresholds, model map, and evaluation.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown('<div class="card">', unsafe_allow_html=True)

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

    st.markdown('</div>', unsafe_allow_html=True)  # close card

