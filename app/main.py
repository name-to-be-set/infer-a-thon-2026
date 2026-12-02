"""
main.py — FastAPI application. All routes defined here.
Run:  uvicorn app.main:app --reload
"""

import uuid
import json
import logging
import os
from datetime import datetime, timezone, timedelta
from typing import List, Optional

from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session, select

from app.database import create_db_and_tables, get_session
from app.models import (
    Order, OrderItem, Customer, Catalogue, Payment, OutboundMessage,
    AuditEntry, StockEvent, OrderStatus, ApprovalState, DecisionStatus,
    MessageType,
)
from app.schemas import (
    MessageReceived, OrderOut, OrderItemOut, ApprovalAction,
    RestockRequest, StockAdjustment, CustomerOut, PaymentOut,
    AuditEntryOut, EvalResult,
)
from app.services import audit as audit_svc, stock as stock_svc
from app.services import approval as approval_svc

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("main")

UPLOAD_DIR = "uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(
    title="WhatsApp Order Desk API",
    description="Infer-a-thon 2026 — Track 1: Agentic Businesses in India",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    create_db_and_tables()
    # Auto-seed if DB is empty
    from app.data.seed_data import seed
    seed()


# ══════════════════════════════════════════════════════════════════════════════
# INBOUND MESSAGE
# ══════════════════════════════════════════════════════════════════════════════

@app.post("/webhook/message", response_model=MessageReceived, tags=["Inbound"])
async def receive_message(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    buyer_raw: str = Form(default=""),
    buyer_id: Optional[str] = Form(default=None),
    msg_type: str = Form(default="text"),
    content: Optional[str] = Form(default=None),
    file: Optional[UploadFile] = File(default=None),
):
    """
    Receive a message from a buyer (text, voice, image, or PDF).
    Starts the full pipeline as a background task.
    Returns immediately with a message_id for tracking.
    """
    from app.pipeline.ingest import detect_type, make_message_hash, is_duplicate

    # Save uploaded file if any
    file_path = None
    filename = None
    if file and file.filename:
        filename = file.filename
        file_path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4()}_{filename}")
        with open(file_path, "wb") as f:
            f.write(await file.read())

    detected_type = detect_type(msg_type, filename)
    text_for_hash = content or (filename or "")
    msg_hash = make_message_hash(buyer_raw or buyer_id or "unknown", text_for_hash)

    # Duplicate check
    if is_duplicate(session, msg_hash):
        raise HTTPException(status_code=409, detail="Duplicate message detected within the last 2 hours.")

    # Create order stub
    order_id = f"ORD-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')[:18]}"
    order = Order(
        id=order_id,
        source_type=detected_type,
        buyer_raw=buyer_raw,
        customer_id=buyer_id,
        status=OrderStatus.received,
        raw_text=content,
        message_hash=msg_hash,
    )
    session.add(order)
    session.commit()

    audit_svc.log(session, "ingest", order_id=order_id,
                  input_summary=f"type={detected_type}, buyer={buyer_raw}",
                  output_summary=f"order created: {order_id}")

    # Fire background pipeline
    background_tasks.add_task(
        run_pipeline,
        order_id=order_id,
        msg_type=detected_type,
        content=content,
        file_path=file_path,
    )

    return MessageReceived(
        message_id=order_id,
        order_id=order_id,
        status="received",
        message="Pipeline started. Poll /orders/{id} for status.",
    )


def run_pipeline(order_id: str, msg_type: str, content: str, file_path: Optional[str]):
    """
    Full pipeline: read → understand → extract → match → decide → reply → guard.
    Runs in a background thread; each step updates the order status and writes an audit row.
    """
    from sqlmodel import Session as _Session
    from app.database import engine as _engine
    from app.pipeline import read, understand, extract, match, decide, reply, guard
    from app.config import settings

    with _Session(_engine) as session:
        order = session.get(Order, order_id)
        if not order:
            return

        try:
            # ── STEP 2: READ ──────────────────────────────────────────────────
            order.status = OrderStatus.reading
            session.add(order)
            session.commit()

            read_result = read.read_message(msg_type, content=content, file_path=file_path)
            text = read_result.text
            order.raw_text = text[:2000]
            audit_svc.log(session, "read", order_id=order_id,
                          input_summary=f"type={msg_type}",
                          output_summary=f"text={text[:200]}",
                          model_used=read_result.model_used,
                          latency_ms=read_result.latency_ms)

            # ── STEP 3: UNDERSTAND ────────────────────────────────────────────
            und = understand.understand(text)
            order.source_language = und.language
            audit_svc.log(session, "understand", order_id=order_id,
                          input_summary=text[:200],
                          output_summary=f"lang={und.language} intent={und.intent}")

            # ── STEP 4: EXTRACT ───────────────────────────────────────────────
            order.status = OrderStatus.extracting
            session.add(order)
            session.commit()

            ext = extract.extract(text)
            order.buyer_raw = order.buyer_raw or ext.buyer_raw
            audit_svc.log(session, "extract", order_id=order_id,
                          input_summary=text[:200],
                          output_summary=f"buyer={ext.buyer_raw} items={len(ext.items)}")

            # Only bail as non-order if the intent says so AND nothing was extracted
            if und.intent not in ("order", "change") and not ext.items:
                order.status = OrderStatus.cancelled
                order.decision = "NO_MATCH"
                order.decision_reasons = json.dumps([f"Message intent is '{und.intent}', and no order items were found."])
                session.add(order)
                session.commit()
                return

            if not ext.items:
                order.status = OrderStatus.asking
                order.decision = "ASK"
                order.decision_reasons = json.dumps(["Could not find any order items in the message. Please list items with quantities."])
                session.add(order)
                session.commit()
                return

            # ── STEP 5: MATCH ─────────────────────────────────────────────────
            order.status = OrderStatus.matching
            session.add(order)
            session.commit()

            # Match buyer
            buyer_match = match.match_buyer(session, order.buyer_raw or "")
            if buyer_match.status == "matched" and buyer_match.best:
                order.customer_id = buyer_match.best.sku  # sku = customer id here
                order.customer_match_score = buyer_match.confidence

            # Match items
            matched_items = []
            unmatched_items = []
            ask_items = []

            for raw_item in ext.items:
                item_match = match.match_item(session, raw_item.text)
                catalogue_item = None
                if item_match.best:
                    catalogue_item = session.get(Catalogue, item_match.best.sku)

                oi = OrderItem(
                    order_id=order_id,
                    raw_text=raw_item.text,
                    sku=item_match.best.sku if item_match.best and item_match.status == "matched" else None,
                    name=catalogue_item.name if catalogue_item else None,
                    qty_requested=raw_item.qty,
                    qty_filled=0,
                    qty_pending=raw_item.qty,
                    unit=raw_item.unit,
                    unit_price=catalogue_item.price if catalogue_item else None,
                    match_score=item_match.confidence,
                    alternatives=json.dumps([
                        {"sku": a.sku, "name": a.name, "score": a.score}
                        for a in item_match.alternatives
                    ]),
                    item_status=item_match.status,
                )
                session.add(oi)

                if item_match.status == "matched" and item_match.best:
                    matched_items.append({
                        "sku": item_match.best.sku,
                        "name": item_match.best.name,
                        "qty": raw_item.qty,
                        "unit": raw_item.unit,
                    })
                elif item_match.status == "ask":
                    ask_items.append(raw_item.text)
                else:
                    unmatched_items.append(raw_item.text)

            session.commit()

            audit_svc.log(session, "match", order_id=order_id,
                          output_summary=f"matched={len(matched_items)} ask={len(ask_items)} no_match={len(unmatched_items)}")

            # ── STEP 6: DECIDE ────────────────────────────────────────────────
            order.status = OrderStatus.deciding
            session.add(order)
            session.commit()

            dec = decide.decide(
                session=session,
                customer_id=order.customer_id,
                matched_items=matched_items,
                unmatched_items=unmatched_items,
                ask_items=ask_items,
                buyer_raw=order.buyer_raw,
            )

            # Update order items with fill amounts
            order_items = session.exec(
                select(OrderItem).where(OrderItem.order_id == order_id)
            ).all()
            for oi in order_items:
                if oi.sku:
                    # Find this item in dec.filled
                    for fd in dec.filled:
                        if fd.sku == oi.sku:
                            oi.qty_filled = fd.qty_to_fill
                            oi.qty_pending = fd.qty_to_fill - fd.qty_to_fill   # 0 if fully filled
                            session.add(oi)
                    for pd in dec.pending:
                        if pd.sku == oi.sku:
                            oi.qty_pending = pd.qty_pending
                            session.add(oi)

            order.decision = dec.status
            order.decision_reasons = json.dumps(dec.reasons)
            order.total_value = dec.total_value
            order.needs_approval = dec.needs_approval
            order.requested_date = datetime.now(timezone.utc) + timedelta(days=ext.requested_date_offset)

            if dec.status in ("ACCEPT", "PARTIAL"):
                order.status = OrderStatus.awaiting_approval
            elif dec.status == "HOLD":
                order.status = OrderStatus.on_hold
                order.approval_state = ApprovalState.pending
            elif dec.status == "ASK":
                order.status = OrderStatus.asking
            session.add(order)
            session.commit()

            audit_svc.log(session, "decide", order_id=order_id,
                          output_summary=f"decision={dec.status} reasons={dec.reasons[:1]}")

            # ── STEP 7: REPLY ─────────────────────────────────────────────────
            buyer_name = order.buyer_raw or "valued customer"
            reply_text = reply.compose_reply(
                decision_status=dec.status,
                reasons=dec.reasons,
                filled_items=[{"name": f.name, "qty_to_fill": f.qty_to_fill} for f in dec.filled],
                pending_items=[{"name": p.name, "qty_pending": p.qty_pending} for p in dec.pending],
                ask_fields=dec.ask_fields,
                buyer_name=buyer_name,
                language=order.source_language,
                total_value=dec.total_value,
            )

            # ── STEP 8: GUARD ─────────────────────────────────────────────────
            guard_result = guard.check(reply_text, order_context=dec.status)
            if guard_result.blocked:
                reply_text = "Order received. Owner will confirm shortly."

            msg = OutboundMessage(
                order_id=order_id,
                to_customer=order.customer_id or order.buyer_raw or "unknown",
                language=order.source_language,
                text=reply_text,
                guard_model=guard_result.model,
                guard_verdict=guard_result.verdict,
                guard_prob_unsafe=guard_result.prob_unsafe,
                commits_money=dec.needs_approval,
                release_state="after_approval" if dec.needs_approval else "immediate",
            )
            session.add(msg)
            session.commit()

            audit_svc.log(session, "reply", order_id=order_id,
                          output_summary=f"guard={guard_result.verdict} prob={guard_result.prob_unsafe}")

        except Exception as e:
            logger.exception(f"Pipeline error for {order_id}: {e}")
            order.status = OrderStatus.cancelled
            order.decision_reasons = json.dumps([f"Pipeline error: {str(e)}"])
            session.add(order)
            session.commit()
            audit_svc.log(session, "pipeline_error", order_id=order_id,
                          success=False, error_message=str(e))


# ══════════════════════════════════════════════════════════════════════════════
# ORDERS
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/orders", tags=["Orders"])
def list_orders(
    status: Optional[str] = None,
    customer_id: Optional[str] = None,
    limit: int = 50,
    session: Session = Depends(get_session),
):
    stmt = select(Order).order_by(Order.created_at.desc())
    if status:
        stmt = stmt.where(Order.status == status)
    if customer_id:
        stmt = stmt.where(Order.customer_id == customer_id)
    orders = session.exec(stmt).all()
    return [
        {
            "id": o.id,
            "buyer": o.buyer_raw or o.customer_id,
            "status": o.status,
            "decision": o.decision,
            "total_value": o.total_value,
            "needs_approval": o.needs_approval,
            "approval_state": o.approval_state,
            "source_type": o.source_type,
            "created_at": o.created_at.isoformat(),
            "updated_at": o.updated_at.isoformat(),
        }
        for o in orders[:limit]
    ]


@app.get("/orders/{order_id}", tags=["Orders"])
def get_order(order_id: str, session: Session = Depends(get_session)):
    order = session.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    items = session.exec(
        select(OrderItem).where(OrderItem.order_id == order_id)
    ).all()

    audit_entries = session.exec(
        select(AuditEntry).where(AuditEntry.order_id == order_id)
        .order_by(AuditEntry.created_at)
    ).all()

    outbound = session.exec(
        select(OutboundMessage).where(OutboundMessage.order_id == order_id)
    ).first()

    return {
        "id": order.id,
        "source_type": order.source_type,
        "source_language": order.source_language,
        "raw_text": order.raw_text,
        "buyer_raw": order.buyer_raw,
        "customer_id": order.customer_id,
        "customer_match_score": order.customer_match_score,
        "status": order.status,
        "decision": order.decision,
        "decision_reasons": order.get_reasons(),
        "needs_approval": order.needs_approval,
        "approval_state": order.approval_state,
        "approved_by": order.approved_by,
        "approved_at": order.approved_at.isoformat() if order.approved_at else None,
        "total_value": order.total_value,
        "requested_date": order.requested_date.isoformat() if order.requested_date else None,
        "cancelled_reason": order.cancelled_reason,
        "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
        "created_at": order.created_at.isoformat(),
        "items": [
            {
                "id": i.id,
                "raw_text": i.raw_text,
                "sku": i.sku,
                "name": i.name,
                "qty_requested": i.qty_requested,
                "qty_filled": i.qty_filled,
                "qty_pending": i.qty_pending,
                "unit": i.unit,
                "unit_price": i.unit_price,
                "match_score": i.match_score,
                "alternatives": i.get_alternatives(),
                "item_status": i.item_status,
            }
            for i in items
        ],
        "outbound_message": {
            "text": outbound.text,
            "language": outbound.language,
            "guard_verdict": outbound.guard_verdict,
            "guard_prob_unsafe": outbound.guard_prob_unsafe,
            "commits_money": outbound.commits_money,
            "release_state": outbound.release_state,
        } if outbound else None,
        "audit": [
            {
                "step": a.step,
                "input_summary": a.input_summary,
                "output_summary": a.output_summary,
                "model_used": a.model_used,
                "latency_ms": a.latency_ms,
                "success": a.success,
                "created_at": a.created_at.isoformat(),
            }
            for a in audit_entries
        ],
    }


# ══════════════════════════════════════════════════════════════════════════════
# APPROVALS
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/approvals", tags=["Approvals"])
def get_approvals(session: Session = Depends(get_session)):
    return approval_svc.get_pending_approvals(session)


@app.post("/orders/{order_id}/approve", tags=["Approvals"])
def approve_order(
    order_id: str,
    action: ApprovalAction,
    session: Session = Depends(get_session),
):
    if action.action == "approve":
        result = approval_svc.approve(session, order_id, approved_by=action.approved_by)
    elif action.action == "reject":
        result = approval_svc.reject(session, order_id, rejected_by=action.approved_by,
                                      reason=action.rejection_reason)
    elif action.action == "complete":
        result = approval_svc.mark_completed(session, order_id)
    else:
        raise HTTPException(status_code=400, detail="action must be approve | reject | complete")

    audit_svc.log(session, "approval", order_id=order_id,
                  input_summary=f"action={action.action}",
                  output_summary=str(result))
    return result


# ══════════════════════════════════════════════════════════════════════════════
# STOCK
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/stock", tags=["Stock"])
def get_stock(session: Session = Depends(get_session)):
    return stock_svc.get_stock_status(session)


@app.get("/stock/{sku}", tags=["Stock"])
def get_stock_item(sku: str, session: Session = Depends(get_session)):
    try:
        return stock_svc.get_one_stock(session, sku)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/stock/{sku}/restock", tags=["Stock"])
def restock_item(
    sku: str,
    body: RestockRequest,
    session: Session = Depends(get_session),
):
    try:
        stock_info, fillable = stock_svc.restock(
            session, sku, body.quantity, supplier=body.supplier, notes=body.notes
        )
        audit_svc.log(session, "restock", input_summary=f"sku={sku} qty={body.quantity}",
                      output_summary=f"new_stock={stock_info['stock']}")
        return {
            "stock": stock_info,
            "fillable_orders": fillable,
            "message": f"{len(fillable)} pending partial order(s) can now be filled." if fillable else "No pending orders affected.",
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/stock/{sku}/adjust", tags=["Stock"])
def adjust_stock(
    sku: str,
    body: StockAdjustment,
    session: Session = Depends(get_session),
):
    try:
        return stock_svc.adjust(session, sku, body.quantity_change, body.reason)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/stock/history/all", tags=["Stock"])
def stock_history(
    sku: Optional[str] = None,
    limit: int = 100,
    session: Session = Depends(get_session),
):
    return stock_svc.get_history(session, sku=sku, limit=limit)


# ══════════════════════════════════════════════════════════════════════════════
# CUSTOMERS / DUES
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/customers", tags=["Customers"])
def list_customers(session: Session = Depends(get_session)):
    customers = session.exec(select(Customer)).all()
    return [
        {
            "id": c.id,
            "name": c.name,
            "phone": c.phone,
            "credit_limit": c.credit_limit,
            "outstanding": c.outstanding,
            "overdue_days": c.overdue_days,
            "overdue_amount": c.overdue_amount,
            "available_credit": c.available_credit(),
            "language": c.language,
            "is_active": c.is_active,
        }
        for c in customers
    ]


@app.get("/customers/{customer_id}/payments", tags=["Customers"])
def get_customer_payments(customer_id: str, session: Session = Depends(get_session)):
    payments = session.exec(
        select(Payment).where(Payment.customer_id == customer_id)
        .order_by(Payment.date.desc())
    ).all()
    return [
        {
            "id": p.id,
            "date": p.date.isoformat(),
            "due_date": p.due_date.isoformat() if p.due_date else None,
            "amount": p.amount,
            "amount_received": p.amount_received,
            "mode": p.mode,
            "status": p.status,
            "reference": p.reference,
        }
        for p in payments
    ]


# ══════════════════════════════════════════════════════════════════════════════
# AUDIT LOG
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/audit", tags=["Audit"])
def get_audit(
    order_id: Optional[str] = None,
    limit: int = 100,
    session: Session = Depends(get_session),
):
    stmt = select(AuditEntry).order_by(AuditEntry.created_at.desc())
    if order_id:
        stmt = stmt.where(AuditEntry.order_id == order_id)
    entries = session.exec(stmt).all()
    return [
        {
            "id": e.id,
            "order_id": e.order_id,
            "step": e.step,
            "input_summary": e.input_summary,
            "output_summary": e.output_summary,
            "model_used": e.model_used,
            "latency_ms": e.latency_ms,
            "cost_usd": e.cost_usd,
            "success": e.success,
            "error_message": e.error_message,
            "created_at": e.created_at.isoformat(),
        }
        for e in entries[:limit]
    ]


# ══════════════════════════════════════════════════════════════════════════════
# EVAL
# ══════════════════════════════════════════════════════════════════════════════

@app.post("/eval/run", tags=["Eval"])
def run_evaluation(session: Session = Depends(get_session)):
    """Run the labelled test set and return the accuracy table."""
    from app.services.eval import run_eval
    result = run_eval(session)
    audit_svc.log(session, "eval", output_summary=f"ran {result['total_cases']} cases")
    return result


# ═════════════════════════════════════════════════════════════════════════════
# CONFIG (for the dashboard)
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/config", tags=["Config"])
def get_config():
    from app.config import settings as s
    return {
        "matching": {
            "accept_score": s.MATCH_ACCEPT_SCORE,
            "gap_min": s.MATCH_GAP_MIN,
            "ask_range": [s.MATCH_ASK_SCORE_LOW, s.MATCH_ASK_SCORE_HIGH],
            "reject_below": s.MATCH_REJECT_SCORE,
            "top_k": s.TOP_K,
        },
        "read": {
            "confidence_threshold": s.READ_CONFIDENCE_THRESHOLD,
        },
        "guard": {
            "unsafe_threshold": s.GUARD_UNSAFE_THRESHOLD,
        },
        "rules": {
            "overdue_days_limit": s.OVERDUE_DAYS_LIMIT,
            "min_order_value": s.MIN_ORDER_VALUE,
            "default_low_stock_threshold": s.DEFAULT_LOW_STOCK_THRESHOLD,
        },
        "models": {
            "embed": s.EMBED_MODEL,
            "rerank": s.RERANK_MODEL,
            "ocr": s.OCR_MODEL,
            "pdf": s.PDF_MODEL,
            "extract": s.EXTRACT_MODEL,
            "speech": s.SPEECH_MODEL,
            "guard": s.GUARD_MODEL,
            "generate": s.GENERATE_MODEL,
        },
        "sie_mode": "mock" if not s.SIE_API_KEY else "live",
    }

