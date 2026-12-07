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
import html as _html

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

# ── Google Stitch pages ──────────────────────────────────────────────────────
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
def _stitch_dir(theme: str) -> _Path | None:
    candidates = (
        _ROOT / "themes" / theme,               # workspace root (local layout)
        _REPO / "themes" / theme,               # vendored into the repo
        _HERE / "stitch" / theme,               # vendored under frontend/
    )
    return next((candidate for candidate in candidates if candidate.is_dir()), None)

_BILL_HANDOFF_SCRIPT = r"""
<script>
  window.addEventListener("orderdesk:prepare-bill", async function (event) {
    const orderId = event.detail && event.detail.orderId;
    if (!orderId) return;

    let panel = document.getElementById("orderdesk-bill-handoff");
    if (!panel) {
      panel = document.createElement("section");
      panel.id = "orderdesk-bill-handoff";
      panel.style.cssText = "margin:20px auto;padding:24px;max-width:980px;border:1px solid #d9e2ec;border-radius:16px;background:#fff;color:#172b4d;font:14px Arial,sans-serif;box-shadow:0 8px 24px rgba(16,24,40,.08)";
      document.body.prepend(panel);
    }
    panel.innerHTML = "<strong>Preparing bill...</strong>";

    const escapeHtml = function (value) {
      return String(value == null ? "" : value).replace(/[&<>\"']/g, function (char) {
        return {"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[char];
      });
    };
    const money = function (value) {
      return "₹" + Number(value || 0).toLocaleString("en-IN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
      });
    };
    const sleep = function (ms) {
      return new Promise(function (resolve) { setTimeout(resolve, ms); });
    };
    // Retries network failures and 5xx responses a bounded number of times.
    // 4xx responses are returned immediately because retrying will not help.
    const fetchWithRetry = async function (url, init, maxAttempts) {
      const attempts = maxAttempts || 3;
      let lastError = null;
      for (let attempt = 1; attempt <= attempts; attempt++) {
        try {
          const res = await fetch(url, init);
          if (res.status < 500 || attempt === attempts) return res;
          lastError = new Error("Server error (" + res.status + ").");
        } catch (networkError) {
          lastError = networkError;
        }
        if (attempt < attempts) await sleep(400 * attempt);
      }
      throw lastError;
    };
    const describeError = function (error) {
      if (error instanceof TypeError) {
        return "Could not reach the OrderDesk API at " + API_BASE +
          " from this browser after several attempts. Check that the backend is running, then try again.";
      }
      return (error && error.message) || "Could not prepare this bill.";
    };

    try {
      const response = await fetchWithRetry(API_BASE + "/orders/" + encodeURIComponent(orderId));
      if (!response.ok) throw new Error("Order could not be loaded (" + response.status + ").");
      const order = await response.json();
      const decision = String(order.decision || "").toUpperCase();
      const items = (order.items || []).filter(function (item) {
        return Number(item.qty_filled || 0) > 0;
      });
      const amount = Number(order.total_value || 0);
      if (["ACCEPT", "PARTIAL"].indexOf(decision) < 0 || amount <= 0 || !items.length) {
        throw new Error("This order is not accepted with billable items yet.");
      }

      const fields = Array.from(document.querySelectorAll("input, textarea"));
      fields.forEach(function (field) {
        const labelText = field.labels ? Array.from(field.labels).map(function (label) {
          return label.innerText || "";
        }).join(" ") : "";
        const hint = [field.id, field.name, field.placeholder, labelText].join(" ");
        if (/order[\s_-]*id/i.test(hint)) {
          field.value = order.id || orderId;
          field.dispatchEvent(new Event("input", {bubbles:true}));
          field.dispatchEvent(new Event("change", {bubbles:true}));
        } else if (/\b(amount|total)\b/i.test(hint)) {
          field.value = amount.toFixed(2);
          field.dispatchEvent(new Event("input", {bubbles:true}));
          field.dispatchEvent(new Event("change", {bubbles:true}));
        }
      });

      const rows = items.map(function (item) {
        const qty = Number(item.qty_filled || 0);
        const unitPrice = Number(item.unit_price || 0);
        return "<tr><td>" + escapeHtml(item.name || item.raw_text || "Item") +
          "</td><td>" + qty + "</td><td>" + money(unitPrice) +
          "</td><td>" + money(unitPrice * qty) + "</td></tr>";
      }).join("");
      panel.innerHTML =
        "<div style='display:flex;justify-content:space-between;align-items:start;gap:16px;flex-wrap:wrap'>" +
        "<div><div style='color:#637083;font-size:12px;font-weight:700;letter-spacing:.08em'>CUSTOMER BILL</div>" +
        "<h2 style='margin:6px 0 0'>Order " + escapeHtml(order.id || orderId) + "</h2></div>" +
        "<div style='font-size:22px;font-weight:700'>" + money(amount) + "</div></div>" +
        "<table style='width:100%;margin-top:20px;border-collapse:collapse;text-align:left'>" +
        "<thead><tr><th style='padding:10px;border-bottom:1px solid #d9e2ec'>Product</th>" +
        "<th style='padding:10px;border-bottom:1px solid #d9e2ec'>Qty</th>" +
        "<th style='padding:10px;border-bottom:1px solid #d9e2ec'>Rate</th>" +
        "<th style='padding:10px;border-bottom:1px solid #d9e2ec'>Line total</th></tr></thead>" +
        "<tbody>" + rows + "</tbody></table>" +
        "<div style='display:flex;justify-content:space-between;align-items:center;margin-top:18px;gap:12px;flex-wrap:wrap'>" +
        "<strong>Total due: " + money(amount) + "</strong>" +
        "<button id='orderdesk-download-bill' type='button' style='padding:10px 16px;border:0;border-radius:8px;background:#176b57;color:#fff;font-weight:700;cursor:pointer'>Download PDF bill</button></div>";
      const downloadButton = panel.querySelector("#orderdesk-download-bill");
      downloadButton.addEventListener("click", async function () {
        downloadButton.disabled = true;
        try {
          const pdfResponse = await fetchWithRetry(API_BASE + "/api/invoice/" + encodeURIComponent(orderId));
          if (!pdfResponse.ok) throw new Error("Bill download failed (" + pdfResponse.status + ").");
          const url = URL.createObjectURL(await pdfResponse.blob());
          const link = document.createElement("a");
          link.href = url;
          link.download = "invoice_" + orderId + ".pdf";
          link.click();
          URL.revokeObjectURL(url);
        } catch (error) {
          panel.insertAdjacentHTML("beforeend", "<p role='alert' style='color:#b42318'>" +
            escapeHtml(describeError(error)) + "</p>");
        } finally {
          downloadButton.disabled = false;
        }
      });
      panel.scrollIntoView({behavior:"smooth", block:"start"});
    } catch (error) {
      panel.innerHTML = "<strong style='color:#b42318'>Bill unavailable:</strong> " +
        escapeHtml(describeError(error)) +
        "<div style='margin-top:12px'><button id='orderdesk-retry-bill' type='button' style='padding:8px 14px;border:1px solid #176b57;border-radius:8px;background:#fff;color:#176b57;font-weight:700;cursor:pointer'>Try again</button></div>";
      const retryButton = panel.querySelector("#orderdesk-retry-bill");
      if (retryButton) {
        retryButton.addEventListener("click", function () {
          window.dispatchEvent(new CustomEvent("orderdesk:prepare-bill", { detail: { orderId: orderId } }));
        });
      }
    }
  });
</script>
"""


def render_stitch_page(filename: str) -> None:
    """Embed one Google Stitch HTML page inside Streamlit's iframe."""
    stitch_dir = _stitch_dir(get_theme())
    if stitch_dir is None:
        st.error(
            f"{get_theme().title()} theme folder not found. Looked in:\n\n"
            + "\n".join(
                f"- `{candidate}"
                for candidate in (
                    _ROOT / "themes" / get_theme(),
                    _REPO / "themes" / get_theme(),
                    _HERE / "stitch" / get_theme(),
                )
            )
        )
        return
    path = stitch_dir / filename
    if not path.exists():
        st.error(f"Stitch page not found: `{path}`")
        return
    html = path.read_text(encoding="utf-8")
    session_id = json.dumps(st.session_state["session_id"])
    api_base = json.dumps(API)
    pending_bill_order_id = st.session_state.pop("pending_bill_order_id", None)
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
      document.addEventListener("DOMContentLoaded", function () {{
        document.querySelectorAll("aside").forEach(function (aside) {{
          aside.remove();
        }});
        const pageByLabel = {{
          "Inbox / Simulator": "inbox",
          "Order Tracker": "order",
          "Daily Summary": "summary",
          "Khata Ledger": "khata",
          "Approval Queue": "approvals",
          "Stock Manager": "stock",
          "Payments & Dues": "payments",
          "Audit Log": "audit",
          "Config & Metrics": "config"
        }};
        document.querySelectorAll("nav a").forEach(function (link) {{
          const label = (link.textContent || "").replace(/\\s+/g, " ").trim();
          const page = pageByLabel[label];
          if (page) {{
            link.href = "?page=" + page;
            link.target = "_top";
          }}
        }});
      }});
    </script>
    """
    session_script += _BILL_HANDOFF_SCRIPT
    html = html.replace(
        "var API_BASE = 'http://localhost:8000';",
        f"var API_BASE = {api_base};",
        1,
    )
    if pending_bill_order_id:
        prepare_bill_script = (
            "<script>window.dispatchEvent(new CustomEvent("
            "'orderdesk:prepare-bill',{detail:{orderId:"
            + json.dumps(pending_bill_order_id)
            + "}}));</script>"
        )
        html = html.replace("</body>", prepare_bill_script + "</body>", 1)
    html = html.replace("</head>", session_script + "</head>", 1)
    html = html.replace(
        "</head>",
        "<style>aside { display: none !important; } main h1 { margin-left: 8px !important; }</style></head>",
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
    _render_page_title("Order Tracker")
    orders = api_get("/orders", timeout=10)
    if orders is None:
        st.error("Could not load this session's orders. Check that the API is running.")
        return
    if not orders:
        _render_dashboard_html(
            '<section class="od-empty"><div class="od-empty-icon">▤</div>'
            "<h2>No orders yet</h2><p>Orders created in this browser session will appear here.</p></section>",
        )
        return

    order_rows = []
    for order in orders:
        order_rows.append([
            f'<span class="od-mono">{_escape_html(order.get("id"))}</span>',
            _escape_html(order.get("buyer") or "Walk-in customer"),
            _status_html(order.get("status")),
            _status_html(order.get("decision") or "Processing"),
            _format_rupees(order.get("total_value")),
            _format_datetime(order.get("created_at")),
        ])
    _render_dashboard_html(
        _dashboard_table(
            ["Order ID", "Buyer / shop", "Status", "Decision", "Order value", "Created"],
            order_rows,
        )
    )
    order_id = st.selectbox("Order details", [order["id"] for order in orders])
    order = api_get(f"/orders/{order_id}", timeout=10)
    if order:
        total = _format_rupees(order.get("total_value"))
        reasons = order.get("decision_reasons") or []
        reasons_html = "".join(
            f"<li>{_escape_html(reason)}</li>" for reason in reasons
        ) or "<li>No additional notes.</li>"
        item_rows = [
            [
                _escape_html(item.get("name") or item.get("raw_text") or "Item"),
                _escape_html(item.get("sku") or "—"),
                _escape_html(item.get("qty_requested", 0)),
                _escape_html(item.get("qty_filled", 0)),
                _format_rupees(
                    float(item.get("unit_price") or 0)
                    * float(item.get("qty_filled") or 0)
                ),
                _status_html(item.get("item_status") or "pending"),
            ]
            for item in order.get("items", [])
        ]
        detail_html = (
            '<section class="od-panel"><div class="od-panel-heading">'
            f'<div><div class="od-kicker">ORDER DETAILS</div><h2>{_escape_html(order_id)}</h2></div>'
            f'<div>{_status_html(order.get("status"))}</div></div>'
            '<div class="od-metrics">'
            f'<div class="od-metric"><span>Buyer</span><strong>{_escape_html(order.get("buyer_raw") or "Walk-in customer")}</strong></div>'
            f'<div class="od-metric"><span>Decision</span><strong>{_escape_html(order.get("decision") or "Processing")}</strong></div>'
            f'<div class="od-metric"><span>Order value</span><strong>{total}</strong></div>'
            f'<div class="od-metric"><span>Approval</span><strong>{_escape_html(order.get("approval_state") or "—")}</strong></div>'
            '</div><h3>Items</h3>'
            + _dashboard_table(
                ["Product", "SKU", "Requested", "Filled", "Line total", "Match"],
                item_rows,
                empty_message="No matched order lines are available.",
            )
            + '<h3>Decision notes</h3><ul class="od-notes">'
            + reasons_html
            + "</ul>"
        )
        outbound = order.get("outbound_message")
        if outbound and outbound.get("text"):
            detail_html += (
                '<h3>Customer reply</h3><div class="od-reply">'
                + _escape_html(outbound["text"])
                + "</div>"
            )
        detail_html += "</section>"
        _render_dashboard_html(detail_html)
        if order.get("decision") in ("ACCEPT", "PARTIAL") and float(order.get("total_value") or 0) > 0:
            if st.button("Prepare bill in Payment Simulator", key=f"prepare-bill-{order_id}"):
                st.session_state["pending_bill_order_id"] = order_id
                st.session_state["page_navigation"] = _PAGE_BY_KEY["inbox"]
                st.session_state["page"] = _PAGE_BY_KEY["inbox"]
                st.rerun()


def render_session_approvals():
    _render_page_title("Approval queue")
    approvals = api_get("/approvals", timeout=10)
    if approvals is None:
        st.error("Could not load this session's approvals. Check that the API is running.")
        return
    if not approvals:
        _render_dashboard_html(
            '<section class="od-empty"><div class="od-empty-icon">✓</div>'
            "<h2>Queue is clear</h2><p>No orders are awaiting approval in this browser session.</p></section>",
        )
        return

    for approval in approvals:
        order_id = approval["order_id"]
        with st.expander(f"{approval.get('buyer') or 'Order'} · {order_id}"):
            items = approval.get("items") or []
            item_rows = [
                [
                    _escape_html(item.get("name") or "Unmatched item"),
                    _escape_html(item.get("sku") or "—"),
                    _escape_html(item.get("qty_requested", 0)),
                    _escape_html(item.get("qty_filled", 0)),
                    f"{float(item.get('match_score') or 0):.0%}",
                ]
                for item in items
            ]
            reasons = approval.get("reasons") or []
            reasons_html = "".join(
                f"<li>{_escape_html(reason)}</li>" for reason in reasons
            ) or "<li>No additional notes.</li>"
            _render_dashboard_html(
                '<section class="od-panel"><div class="od-panel-heading">'
                f'<div><div class="od-kicker">REVIEW REQUIRED</div><h2>{_escape_html(approval.get("buyer") or "Customer")} · {_escape_html(order_id)}</h2></div>'
                f'<div>{_status_html(approval.get("status") or "awaiting_approval")}</div></div>'
                '<div class="od-metrics">'
                f'<div class="od-metric"><span>Order value</span><strong>{_format_rupees(approval.get("total_value"))}</strong></div>'
                f'<div class="od-metric"><span>Items</span><strong>{len(items)}</strong></div>'
                f'<div class="od-metric"><span>Received</span><strong>{_format_datetime(approval.get("created_at"))}</strong></div>'
                '</div><h3>Order lines</h3>'
                + _dashboard_table(
                    ["Product", "SKU", "Requested", "Filled", "Match confidence"],
                    item_rows,
                    empty_message="No item details were returned.",
                )
                + '<h3>Why it needs review</h3><ul class="od-notes">'
                + reasons_html
                + "</ul></section>",
            )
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
    _render_page_title("Payments & dues")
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
    _render_page_title("Daily Summary")
    summary = api_get("/api/daily-summary", timeout=10)
    if summary is None:
        st.error("Could not load this session's summary. Check that the API is running.")
        return

    metrics = [
        ("Orders today", str(summary["orders"]), "Orders in this browser session"),
        ("Order value", _format_rupees(summary["order_value"]), "Priced orders today"),
        ("Payments received", _format_rupees(summary["money_received"]), "Verified payments only"),
        ("Khata outstanding", _format_rupees(summary["khata_outstanding"]), "Unpaid order balance"),
    ]
    cards = "".join(
        '<article class="od-summary-card"><span>'
        + _escape_html(label)
        + '</span><strong>'
        + _escape_html(value)
        + '</strong><small>'
        + _escape_html(description)
        + "</small></article>"
        for label, value, description in metrics
    )
    _render_dashboard_html(
        '<section class="od-summary-grid">'
        + cards
        + '</section><div class="od-date">Session report · '
        + _escape_html(summary["date"])
        + "</div>"
    )
    if summary["orders"] == 0 and summary["money_received"] == 0:
        st.info("No order or payment activity in this browser session today.")
    if summary["low_stock_items"]:
        st.subheader("Low-stock products")
        low_stock_rows = [
            [
                _escape_html(item.get("sku") or "—"),
                _escape_html(item.get("name") or "Unknown product"),
                _escape_html(item.get("stock", 0)),
                _status_html(item.get("status") or "low"),
            ]
            for item in summary["low_stock_items"]
        ]
        _render_dashboard_html(
            _dashboard_table(
                ["SKU", "Product", "Available stock", "Stock status"],
                low_stock_rows,
            )
        )


def render_session_khata():
    _render_page_title("Khata ledger")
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
    _render_page_title("Audit Log")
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


def _escape_html(value) -> str:
    return _html.escape(str(value if value is not None else ""))


def _format_rupees(value) -> str:
    try:
        return f"₹{float(value or 0):,.2f}"
    except (TypeError, ValueError):
        return "—"


def _format_datetime(value) -> str:
    if not value:
        return "—"
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone().strftime("%d %b %Y, %I:%M %p")
    except (TypeError, ValueError):
        return _escape_html(value)


def _status_html(value) -> str:
    status = str(value or "unknown")
    palette = {
        "approved": ("#e5f7ed", "#16794b"),
        "completed": ("#e5f7ed", "#16794b"),
        "payment_verified": ("#e5f7ed", "#16794b"),
        "awaiting_approval": ("#fff4d6", "#9a6700"),
        "awaiting_payment": ("#fff4d6", "#9a6700"),
        "on_hold": ("#fff4d6", "#9a6700"),
        "partial": ("#eaf1ff", "#315eae"),
        "partially_filled": ("#eaf1ff", "#315eae"),
        "rejected": ("#ffebeb", "#b42318"),
        "cancelled": ("#ffebeb", "#b42318"),
        "failed": ("#ffebeb", "#b42318"),
    }
    background, foreground = palette.get(status.lower(), ("#eef1f5", "#475467"))
    return (
        f'<span class="od-status" style="background:{background};color:{foreground}">'
        f"{_escape_html(status.replace('_', ' ').title())}</span>"
    )


def _dashboard_table(headers, rows, empty_message="No records to display.") -> str:
    header_html = "".join(f"<th>{_escape_html(header)}</th>" for header in headers)
    if rows:
        body_html = "".join(
            "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
            for row in rows
        )
    else:
        body_html = (
            f'<tr><td class="od-table-empty" colspan="{len(headers)}">'
            f"{_escape_html(empty_message)}</td></tr>"
        )
    return (
        '<div class="od-table-wrap"><table class="od-table"><thead><tr>'
        + header_html
        + "</tr></thead><tbody>"
        + body_html
        + "</tbody></table></div>"
    )


def _dashboard_styles() -> str:
    return """
    <style>
      .od-table-wrap{overflow-x:auto;border:1px solid #e4e7ec;border-radius:14px;background:#fff;margin:12px 0 22px}
      .od-table{border-collapse:collapse;width:100%;font-size:14px}
      .od-table th{background:#f8fafc;color:#667085;font-size:11px;text-align:left;text-transform:uppercase;letter-spacing:.07em;padding:13px 15px;white-space:nowrap}
      .od-table td{padding:14px 15px;border-top:1px solid #eef0f3;color:#344054;vertical-align:middle}
      .od-table tbody tr:hover{background:#fbfcfe}
      .od-table-empty{text-align:center!important;color:#667085!important;padding:30px!important}
      .od-mono{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-weight:650;color:#253858}
      .od-status{display:inline-flex;align-items:center;border-radius:999px;padding:4px 10px;font-weight:650;font-size:12px;white-space:nowrap}
      .od-panel{border:1px solid #e4e7ec;border-radius:16px;background:#fff;padding:22px;margin-top:12px}
      .od-panel-heading{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:16px}
      .od-panel h2{margin:3px 0 0;font-size:20px;color:#101828}
      .od-panel h3{margin:22px 0 8px;font-size:14px;color:#344054}
      .od-kicker{font-size:10px;font-weight:700;letter-spacing:.12em;color:#667085}
      .od-metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:16px 0}
      .od-metric,.od-summary-card{display:flex;flex-direction:column;gap:7px;border:1px solid #eaecf0;border-radius:12px;padding:14px;background:#fcfcfd}
      .od-metric span,.od-summary-card span{font-size:12px;color:#667085}
      .od-metric strong{font-size:15px;color:#101828}
      .od-notes{margin:0;padding:0 0 0 20px;color:#475467;font-size:13px;line-height:1.75}
      .od-reply{border-left:3px solid #5b65d8;background:#f7f7ff;border-radius:4px;padding:13px;color:#344054;white-space:pre-wrap}
      .od-empty{border:1px dashed #d0d5dd;border-radius:16px;background:#fcfcfd;padding:42px 18px;text-align:center;color:#667085}
      .od-empty h2{margin:8px 0;color:#101828;font-size:18px}
      .od-empty p{margin:0;font-size:13px}
      .od-empty-icon{margin:auto;width:42px;height:42px;border-radius:50%;display:grid;place-items:center;background:#eef2ff;color:#4f46e5;font-size:22px}
      .od-summary-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;margin:12px 0}
      .od-summary-card{padding:19px;min-height:110px}
      .od-summary-card strong{font-size:25px;line-height:1.2;color:#101828}
      .od-summary-card small{font-size:11px;color:#667085}
      .od-date{color:#667085;font-size:12px;margin:4px 0 18px}
    </style>
    """


def _render_dashboard_html(markup: str) -> None:
    st.markdown(_dashboard_styles(), unsafe_allow_html=True)
    st.markdown(markup, unsafe_allow_html=True)


def _render_page_title(title: str) -> None:
    st.markdown(
        '<h1 class="od-page-title">'
        f"{_escape_html(title)}</h1>",
        unsafe_allow_html=True,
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
    current_theme = get_theme()
    theme_label = (
        "☀️ Switch to light theme"
        if current_theme == "dark"
        else "🌙 Switch to dark theme"
    )
    if st.button(theme_label, key="theme-toggle"):
        st.session_state["theme"] = "light" if current_theme == "dark" else "dark"
        st.rerun()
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
    _render_page_title("Stock Manager")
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

