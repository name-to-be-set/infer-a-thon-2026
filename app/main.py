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

from fastapi import FastAPI, Depends, HTTPException, BackgroundTasks, UploadFile, File, Form, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session, select

from app.database import (
    create_db_and_tables,
    engine,
    get_session,
    get_session_id,
)
from app.models import (
    Order, OrderItem, Customer, Catalogue, Payment, OutboundMessage,
    AuditEntry, StockEvent, Delivery, Invoice, OrderStatus, ApprovalState,
    DecisionStatus, MessageType,
)
from app.schemas import (
    MessageReceived, OrderOut, OrderItemOut, ApprovalAction,
    RestockRequest, StockAdjustment, CustomerOut, PaymentOut,
    AuditEntryOut, EvalResult,
)
from app.services import audit as audit_svc, stock as stock_svc
from app.services.stock_assistant import process_stock_report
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
    with Session(engine) as session:
        database_is_empty = session.exec(select(Catalogue)).first() is None
    if database_is_empty:
        from app.data.seed_data import seed
        seed()


def _session_order(session: Session, order_id: str) -> Optional[Order]:
    return session.exec(
        select(Order).where(
            Order.id == order_id,
            Order.session_id == get_session_id(session),
        )
    ).first()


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

    # Read uploaded bytes once so duplicate detection is based on content.
    file_path = None
    filename = None
    file_bytes = None
    if file and file.filename:
        filename = file.filename
        file_bytes = await file.read()

    detected_type = detect_type(msg_type, filename)
    text_for_hash = content if content is not None else (file_bytes or filename or "")
    msg_hash = make_message_hash(buyer_raw or buyer_id or "unknown", text_for_hash)

    # Duplicate check
    if is_duplicate(session, msg_hash):
        raise HTTPException(status_code=409, detail="Duplicate message detected within the last 2 hours.")

    if filename and file_bytes is not None:
        file_path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4()}_{filename}")
        with open(file_path, "wb") as f:
            f.write(file_bytes)

    # Create order stub
    order_id = f"ORD-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')[:18]}"
    order = Order(
        id=order_id,
        session_id=get_session_id(session),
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
        session_id=get_session_id(session),
    )

    return MessageReceived(
        message_id=order_id,
        order_id=order_id,
        status="received",
        message="Pipeline started. Poll /orders/{id} for status.",
    )


def _handle_payment_split_message(session: Session, order: Order, text: str) -> bool:
    """Attach a payment split reply to the customer's latest open order."""
    from app.pipeline import guard, match, reply
    from app.services.payment import PaymentService

    amount_now = reply.payment_split_amount(text)
    if amount_now is None:
        return False

    customer = session.get(Customer, order.customer_id) if order.customer_id else None
    if not customer and order.customer_id:
        customer = session.exec(
            select(Customer).where(Customer.phone == order.customer_id)
        ).first()
    if not customer and order.buyer_raw:
        customer_match = match.match_buyer(session, order.buyer_raw)
        if customer_match.status == "matched" and customer_match.best:
            customer = session.get(Customer, customer_match.best.sku)

    prior_order = None
    if customer:
        order.customer_id = customer.id
        prior_order = session.exec(
            select(Order)
            .where(
                Order.customer_id == customer.id,
                Order.session_id == get_session_id(session),
                Order.id != order.id,
                Order.total_value.is_not(None),
                Order.total_value > 0,
                Order.status.in_([
                    OrderStatus.awaiting_approval,
                    OrderStatus.approved,
                    OrderStatus.awaiting_payment,
                    OrderStatus.quoted,
                    OrderStatus.partially_filled,
                ]),
            )
            .order_by(Order.created_at.desc())
        ).first()

    valid_order = bool(
        prior_order
        and prior_order.total_value is not None
        and 0 <= amount_now <= prior_order.total_value
    )
    if valid_order:
        proposal = PaymentService(session).propose_partial_payment(
            customer_id=customer.id,
            order_id=prior_order.id,
            amount_now=amount_now,
            order_total=prior_order.total_value,
        )
        split = {
            "pay_now": proposal["pay_now"],
            "khata": proposal["khata"],
        }
        source_order = prior_order
        decision_status = "ASK"
        order.status = OrderStatus.awaiting_payment
        order.decision = "ASK"
        order.decision_reasons = json.dumps(
            ["Payment split awaiting customer confirmation."]
        )
        order.needs_approval = False
    else:
        split = None
        source_order = order
        decision_status = "HOLD"
        order.status = OrderStatus.on_hold
        order.decision = "HOLD"
        order.decision_reasons = json.dumps(["Shopkeeper review required."])
        order.needs_approval = True
        order.approval_state = ApprovalState.pending

    order.source_language = order.source_language or "hi-en"
    session.add(order)
    session.commit()

    buyer_name = customer.name if customer else (order.buyer_raw or "valued customer")
    reply_text = reply.compose_reply(
        decision_status=decision_status,
        reasons=[],
        filled_items=[],
        pending_items=[],
        ask_fields=[],
        buyer_name=buyer_name,
        language=order.source_language,
        total_value=float(source_order.total_value or 0),
        session=session,
        order_id=source_order.id,
        payment_split=split,
    )
    guard_result = guard.check(reply_text, order_context=decision_status)
    if guard_result.blocked:
        reply_text = reply.neutral_safe_reply(buyer_name, order.source_language)
        replacement_guard = guard.check(reply_text, order_context=decision_status)
        if replacement_guard.blocked:
            raise RuntimeError("Neutral guard replacement was blocked")

    session.add(OutboundMessage(
        order_id=order.id,
        to_customer=customer.id if customer else order.buyer_raw or "unknown",
        language=order.source_language,
        text=reply_text,
        guard_model=guard_result.model,
        guard_verdict=guard_result.verdict,
        guard_prob_unsafe=guard_result.prob_unsafe,
        commits_money=False,
        release_state="immediate",
    ))
    session.commit()
    audit_svc.log(
        session,
        "reply",
        order_id=order.id,
        output_summary=f"payment_split={'proposed' if valid_order else 'shopkeeper_handover'}",
    )
    return True


def run_pipeline(
    order_id: str,
    msg_type: str,
    content: str,
    file_path: Optional[str],
    session_id: str = "",
):
    """
    Full pipeline: read → understand → extract → match → decide → reply → guard.
    Runs in a background thread; each step updates the order status and writes an audit row.
    """
    from sqlmodel import Session as _Session
    from app.database import engine as _engine
    from app.pipeline import read, understand, extract, match, decide, reply, guard, product_info
    from app.config import settings

    with _Session(_engine) as session:
        session.info["session_id"] = session_id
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

            if (
                und.intent not in ("order", "change")
                and reply.payment_split_amount(text) is not None
                and _handle_payment_split_message(session, order, text)
            ):
                return

            product_response = (
                product_info.answer_product_question(session, text, und.language)
                if und.intent == "question"
                else None
            )
            if product_response is not None:
                product_answer = product_response.text
                guard_result = guard.check(
                    product_answer, order_context="product_info"
                )
                if guard_result.blocked:
                    product_answer = "Please ask the shopkeeper for product information."
                    guard_result = guard.check(
                        product_answer, order_context="product_info"
                    )
                    if guard_result.blocked:
                        raise RuntimeError("Product information reply failed the guard")

                needs_clarification = product_response.needs_clarification
                order.status = (
                    OrderStatus.asking if needs_clarification
                    else OrderStatus.completed
                )
                order.decision = "ASK" if needs_clarification else "ANSWERED"
                order.decision_reasons = json.dumps([
                    "Product details need clarification."
                    if needs_clarification
                    else "Product information answered from the active catalogue."
                ])
                session.add(order)
                session.commit()
                session.add(OutboundMessage(
                    order_id=order_id,
                    to_customer=order.customer_id or order.buyer_raw or "unknown",
                    language=und.language,
                    text=product_answer,
                    guard_model=guard_result.model,
                    guard_verdict=guard_result.verdict,
                    guard_prob_unsafe=guard_result.prob_unsafe,
                    commits_money=False,
                    release_state="immediate",
                ))
                session.commit()
                audit_svc.log(
                    session,
                    "product_info",
                    order_id=order_id,
                    input_summary=text[:200],
                    output_summary=product_answer,
                    model_used="catalogue",
                )
                return

            # ── STEP 4: EXTRACT ───────────────────────────────────────────────
            order.status = OrderStatus.extracting
            session.add(order)
            session.commit()

            ext = extract.extract(text)
            order.buyer_raw = order.buyer_raw or ext.buyer_raw
            audit_svc.log(session, "extract", order_id=order_id,
                          input_summary=text[:200],
                          output_summary=f"buyer={ext.buyer_raw} items={len(ext.items)}")

            # Repeat order ("same as last time"): reuse the items of the most
            # similar past order found with SIE embed + rerank.
            if match.is_repeat_request(text) and not ext.items:
                if not order.customer_id:
                    early_buyer = match.match_buyer(session, order.buyer_raw or ext.buyer_raw or "")
                    if early_buyer.status == "matched" and early_buyer.best:
                        order.customer_id = early_buyer.best.sku
                        order.customer_match_score = early_buyer.confidence
                repeat = match.match_repeat_order(
                    session, order.customer_id, text, exclude_order_id=order_id
                )
                if repeat:
                    ext.items = [
                        extract.RawItem(
                            text=item["name"], qty=item["qty"], unit=item["unit"]
                        )
                        for item in repeat["items"]
                    ]
                    session.add(order)
                    session.commit()
                    audit_svc.log(
                        session,
                        "match_repeat",
                        order_id=order_id,
                        model_used=repeat["model_used"],
                        input_summary=text[:200],
                        output_summary=(
                            f"repeat -> {repeat['summary']}, "
                            f"confidence {repeat['confidence']:.2f}"
                        ),
                    )

            # Only bail as non-order if the intent says so AND nothing was extracted
            if und.intent not in ("order", "change") and not ext.items:
                order.status = OrderStatus.cancelled
                order.decision = "NO_MATCH"
                order.decision_reasons = json.dumps([f"Message intent is '{und.intent}', and no order items were found."])
                session.add(order)
                session.commit()
                return

            if not ext.items:
                decision = decide.decide(
                    session=session,
                    customer_id=order.customer_id,
                    matched_items=[],
                    unmatched_items=[],
                    ask_items=[],
                    buyer_raw=order.buyer_raw,
                    missing_fields=ext.missing_fields or ["items", "quantity"],
                )
                order.status = OrderStatus.asking
                order.decision = decision.status
                order.decision_reasons = json.dumps(decision.reasons)
                session.add(order)
                session.commit()
                audit_svc.log(
                    session,
                    "decide",
                    order_id=order_id,
                    output_summary=f"decision={decision.status} reasons={decision.reasons}",
                )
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
            audit_svc.log(
                session,
                "match_buyer",
                order_id=order_id,
                model_used=buyer_match.model_used,
                input_summary=order.buyer_raw or "",
                output_summary=(
                    f"buyer '{order.buyer_raw or ''}' -> "
                    f"{buyer_match.best.name if buyer_match.best else 'no match'}, "
                    f"confidence {buyer_match.confidence:.2f} ({buyer_match.status})"
                ),
            )

            # Match items
            matched_items = []
            unmatched_items = []
            ask_items = []
            match_details = []
            models_used = set()

            for raw_item in ext.items:
                item_match = match.match_item(session, raw_item.text)
                if item_match.model_used:
                    models_used.add(item_match.model_used)
                if item_match.best:
                    match_details.append(
                        f"'{raw_item.text}' -> {item_match.best.name}, "
                        f"confidence {item_match.confidence:.2f} ({item_match.status})"
                    )
                catalogue_item = None
                if item_match.best:
                    catalogue_item = session.get(Catalogue, item_match.best.sku)

                oi = OrderItem(
                    order_id=order_id,
                    raw_text=raw_item.text,
                    sku=item_match.best.sku if item_match.best and item_match.status == "matched" else None,
                    product_id=catalogue_item.id if catalogue_item else None,
                    name=catalogue_item.name if catalogue_item else None,
                    qty_requested=raw_item.qty,
                    qty=raw_item.qty,
                    line_total=(catalogue_item.price * raw_item.qty) if catalogue_item else None,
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

            audit_svc.log(
                session,
                "match",
                order_id=order_id,
                model_used=" + ".join(sorted(models_used)) if models_used else settings.GENERATE_MODEL,
                input_summary="; ".join(item.text for item in ext.items)[:200],
                output_summary=(
                    f"matched={len(matched_items)} ask={len(ask_items)} "
                    f"no_match={len(unmatched_items)} | " + "; ".join(match_details)
                ),
            )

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
                missing_fields=[
                    field for field in ext.missing_fields
                    if field in ("item", "quantity")
                ],
            )
            handover_required = reply.requires_handover(text)
            if handover_required:
                dec.status = "HOLD"
                dec.needs_approval = True
                dec.reasons.append("Shopkeeper review required.")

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
                            oi.line_total = (oi.unit_price or 0) * fd.qty_to_fill
                            session.add(oi)
                    for pd in dec.pending:
                        if pd.sku == oi.sku:
                            oi.qty_pending = pd.qty_pending
                            session.add(oi)

            order.decision = dec.status
            order.decision_reasons = json.dumps(dec.reasons)
            order.total_value = dec.total_value
            order.total = dec.total_value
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
            matched_customer = session.get(Customer, order.customer_id) if order.customer_id else None
            buyer_name = matched_customer.name if matched_customer else (
                order.buyer_raw or "valued customer"
            )
            try:
                reply_text = reply.compose_reply(
                    decision_status=dec.status,
                    reasons=dec.reasons,
                    filled_items=[
                        {
                            "name": item.name,
                            "sku": item.sku,
                            "qty_to_fill": item.qty_to_fill,
                            "qty_requested": item.qty_requested,
                            "qty_pending": item.qty_pending,
                            "unit_price": item.unit_price,
                        }
                        for item in dec.filled
                    ],
                    pending_items=[
                        {
                            "name": item.name,
                            "sku": item.sku,
                            "qty_requested": item.qty_requested,
                            "qty_pending": item.qty_pending,
                            "unit_price": item.unit_price,
                        }
                        for item in dec.pending
                    ],
                    ask_fields=dec.ask_fields,
                    buyer_name=buyer_name,
                    language=order.source_language,
                    total_value=dec.total_value,
                    session=session,
                    order_id=order_id,
                )
            except Exception as _e:
                logger.warning(f"Reply composition failed for {order_id}: {_e}; using neutral reply")
                reply_text = reply.neutral_safe_reply(buyer_name, order.source_language)

            # ── STEP 8: GUARD ─────────────────────────────────────────────────
            guard_result = guard.check(reply_text, order_context=dec.status)
            if guard_result.blocked:
                reply_text = reply.neutral_safe_reply(buyer_name, order.source_language)
                replacement_guard = guard.check(reply_text, order_context=dec.status)
                if replacement_guard.blocked:
                    raise RuntimeError("Neutral guard replacement was blocked")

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
            err_type = type(e).__name__
            err_msg = str(e) or err_type
            logger.exception(f"Pipeline error for {order_id}: {err_type}: {err_msg}")
            order.status = OrderStatus.cancelled
            order.decision_reasons = json.dumps([f"Pipeline error: {err_type}: {err_msg}"])
            session.add(order)
            session.commit()
            audit_svc.log(session, "pipeline_error", order_id=order_id,
                          success=False, error_message=f"{err_type}: {err_msg}")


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
    stmt = (
        select(Order)
        .where(Order.session_id == get_session_id(session))
        .order_by(Order.created_at.desc())
    )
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
    order = _session_order(session, order_id)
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
    delivery = session.exec(
        select(Delivery).where(Delivery.order_id == order_id)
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
        "delivery": {
            "id": delivery.id,
            "partner": delivery.partner,
            "status": delivery.status,
            "requested_at": delivery.requested_at.isoformat(),
        } if delivery else None,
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
    if not _session_order(session, order_id):
        raise HTTPException(status_code=404, detail="Order not found")

    if action.action == "approve":
        try:
            result = approval_svc.approve(
                session, order_id, approved_by=action.approved_by
            )
        except ValueError as e:
            # Gate failed: the order stays awaiting_payment and the shopkeeper
            # has already been alerted with approve-khata / reject options.
            raise HTTPException(status_code=409, detail=str(e))
    elif action.action == "approve_khata":
        order = _session_order(session, order_id)
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")
        order.khata_approved_by = action.approved_by
        order.needs_approval = True
        session.add(order)
        session.commit()
        try:
            result = approval_svc.approve(
                session, order_id, approved_by=action.approved_by
            )
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))
    elif action.action == "reject":
        result = approval_svc.reject(session, order_id, rejected_by=action.approved_by,
                                      reason=action.rejection_reason)
    elif action.action == "complete":
        result = approval_svc.mark_completed(
            session, order_id, completed_by=action.approved_by
        )
    else:
        raise HTTPException(
            status_code=400,
            detail="action must be approve | approve_khata | reject | complete",
        )

    return result


# ══════════════════════════════════════════════════════════════════════════════
# STOCK
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/stock", tags=["Stock"])
def get_stock(session: Session = Depends(get_session)):
    return stock_svc.get_stock_status(session)


@app.get("/stock/low-stock", tags=["Stock Management"])
def get_low_stock_items(session: Session = Depends(get_session)):
    """Below-threshold SKUs with the best recommended distributor."""
    from app.services.distributor import DistributorService

    service = DistributorService(session)
    low_stock_items = service.check_low_stock_items()

    result = []
    for item in low_stock_items:
        best = service.suggest_best_distributor(item["sku"])
        result.append({
            "sku": item["sku"],
            "name": item.get("name"),
            "current_stock": item["current_stock"],
            "low_threshold": item["threshold"],
            "gap": item["shortage"],
            "best_distributor": {
                "id": best.id,
                "name": best.name,
                "lead_time_days": best.lead_time_days,
                "reliability_score": best.reliability_score,
            } if best else None,
        })
    return result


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


@app.post("/stock/assistant/report", tags=["Stock Management"])
def stock_assistant_report(
    text: str = Form(""),
    audio: Optional[UploadFile] = File(None),
    image: Optional[UploadFile] = File(None),
    session: Session = Depends(get_session),
):
    max_upload_bytes = 10 * 1024 * 1024
    audio_bytes = None
    audio_format = None
    image_bytes = None

    if audio:
        audio_format = os.path.splitext(audio.filename or "")[1].lower().lstrip(".")
        if not audio_format:
            audio_format = {
                "audio/wav": "wav",
                "audio/x-wav": "wav",
                "audio/mpeg": "mp3",
                "audio/mp3": "mp3",
                "audio/ogg": "ogg",
                "audio/mp4": "m4a",
                "audio/x-m4a": "m4a",
                "audio/webm": "webm",
                "audio/flac": "flac",
            }.get(audio.content_type or "")
        audio_bytes = audio.file.read(max_upload_bytes + 1)
        if len(audio_bytes) > max_upload_bytes:
            raise HTTPException(status_code=413, detail="Audio file exceeds 10 MB.")
        if not audio_bytes:
            raise HTTPException(status_code=422, detail="Audio file is empty.")
        if not (audio.content_type or "").startswith("audio/"):
            raise HTTPException(status_code=415, detail="Upload an audio file.")

    if image:
        image_bytes = image.file.read(max_upload_bytes + 1)
        if len(image_bytes) > max_upload_bytes:
            raise HTTPException(status_code=413, detail="Image file exceeds 10 MB.")
        if not image_bytes:
            raise HTTPException(status_code=422, detail="Image file is empty.")
        if image.content_type not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(
                status_code=415,
                detail="Upload a JPEG, PNG, or WebP image.",
            )

    try:
        return process_stock_report(
            session,
            text=text,
            audio=audio_bytes,
            audio_format=audio_format,
            image=image_bytes,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except RuntimeError as e:
        logger.warning("Stock assistant could not process report: %s", e)
        raise HTTPException(status_code=502, detail=str(e))
    except Exception:
        logger.exception("Stock assistant failed while applying a report")
        raise HTTPException(
            status_code=500,
            detail=(
                "The result could not be confirmed. Check stock history before "
                "retrying to avoid applying the same report twice."
            ),
        ) from e


@app.get("/stock/history/all", tags=["Stock"])
def stock_history(
    sku: Optional[str] = None,
    limit: int = 100,
    session: Session = Depends(get_session),
):
    return stock_svc.get_history(session, sku=sku, limit=limit)


# ══════════════════════════════════════════════════════════════════════════════
# PAYMENTS & PAYMENT WEBHOOKS
# ══════════════════════════════════════════════════════════════════════════════

@app.post("/webhook/payment", tags=["Payments"])
def handle_payment_webhook(
    order_id: str,
    amount: float,
    reference: str,
    status: str = "success",
    session: Session = Depends(get_session),
):
    """
    Handle payment webhook from Razorpay / UPI provider.
    Called when customer completes payment.
    
    Args:
        order_id: Order ID for which payment was made
        amount: Payment amount in rupees
        reference: Unique payment reference (to detect duplicates)
        status: Payment status ("success", "failed", "pending")
    
    Returns:
        {"success": bool, "payment_id": str, "status": str, "error": str?}
    """
    from app.services.payment import PaymentService

    order = session.get(Order, order_id)
    if not order or (
        get_session_id(session)
        and order.session_id != get_session_id(session)
    ):
        raise HTTPException(status_code=404, detail="Order not found")
    if not get_session_id(session):
        session.info["session_id"] = order.session_id
    
    service = PaymentService(session)
    result = service.handle_payment_webhook(
        order_id=order_id,
        amount=amount,
        reference=reference,
        status_code=status
    )
    
    if result["success"]:
        audit_svc.log(session, "payment_webhook", order_id=order_id,
                      input_summary=f"ref={reference} amt={amount}",
                      output_summary=f"status={result.get('status')}")
        return {"success": True, "payment_id": result.get("payment_id"), "status": result.get("status")}
    else:
        audit_svc.log(session, "payment_webhook", order_id=order_id,
                      input_summary=f"ref={reference} amt={amount}",
                      output_summary=f"error={result.get('error')}", success=False)

        # A gateway rejection is customer-facing: apologise and offer the next
        # step. The message is composed from DB facts and guard-checked like
        # every other outgoing message.
        if result.get("customer_apology"):
            from app.pipeline import guard as guard_svc, reply as reply_svc

            order = session.get(Order, order_id)
            if not order:
                return {"success": False, "error": f"Order {order_id} not found"}, 400
            customer = session.get(Customer, order.customer_id) if order.customer_id else None
            buyer_name = customer.name if customer else (order.buyer_raw or "valued customer")
            reply_text = reply_svc.compose_payment_failure_reply(
                customer_name=buyer_name,
                language=order.source_language,
                order_id=order_id,
                session=session,
            )
            guard_result = guard_svc.check(reply_text, order_context="ASK")
            if guard_result.blocked:
                reply_text = reply_svc.neutral_safe_reply(
                    buyer_name, order.source_language
                )
            session.add(OutboundMessage(
                order_id=order_id,
                to_customer=order.customer_id or order.buyer_raw or "unknown",
                language=order.source_language,
                text=reply_text,
                guard_model=guard_result.model,
                guard_verdict=guard_result.verdict,
                guard_prob_unsafe=guard_result.prob_unsafe,
                commits_money=False,
                release_state="immediate",
            ))
            session.commit()
            audit_svc.log(session, "reply", order_id=order_id,
                          output_summary="payment_failure_apology guard="
                                         f"{guard_result.verdict}")
        return {"success": False, "error": result.get("error")}, 400


@app.post("/payments/simulate", tags=["Payments"])
async def simulate_payment(
    order_id: str = Form(...),
    amount: float = Form(...),
    reference: str = Form(...),
    payer_upi_id: str = Form(default="", max_length=256),
    screenshot: Optional[UploadFile] = File(default=None),
    session: Session = Depends(get_session),
):
    """
    Customer-side simulator. We cannot see money inside a UPI app, so this only
    saves an UNVERIFIED attempt for the shopkeeper. A screenshot is stored as a
    note and is never proof — only /webhook/payment can verify money.
    """
    from app.services.payment import PaymentService

    proof_name = None
    if screenshot and screenshot.filename:
        if screenshot.content_type not in ("image/jpeg", "image/png"):
            raise HTTPException(
                status_code=415,
                detail="Payment screenshots must be JPEG or PNG images.",
            )
        screenshot_bytes = await screenshot.read(10 * 1024 * 1024 + 1)
        if len(screenshot_bytes) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="Payment screenshots must be 10 MB or smaller.",
            )
        proof_name = os.path.basename(screenshot.filename)
        file_path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4()}_{proof_name}")
        with open(file_path, "wb") as f:
            f.write(screenshot_bytes)

    result = PaymentService(session).record_simulated_payment(
        order_id=order_id,
        amount=amount,
        reference=reference,
        proof_image=proof_name,
        payer_upi_id=payer_upi_id,
    )
    audit_svc.log(
        session,
        "payment_simulated",
        order_id=order_id,
        input_summary=f"ref={reference} amt={amount} screenshot={bool(proof_name)}",
        output_summary=str(result),
        success=bool(result.get("success")),
    )
    if not result.get("success"):
        raise HTTPException(status_code=409, detail=result.get("error", "Duplicate payment"))
    return result


@app.get("/payments", tags=["Payments"])
def list_session_payments(session: Session = Depends(get_session)):
    payments = session.exec(
        select(Payment)
        .where(Payment.session_id == get_session_id(session))
        .order_by(Payment.date.desc())
    ).all()
    return [
        {
            "id": payment.id,
            "order_id": payment.order_id,
            "customer_id": payment.customer_id,
            "date": payment.date.isoformat(),
            "amount": payment.amount,
            "amount_received": payment.amount_received,
            "mode": payment.mode,
            "status": payment.status,
            "reference": payment.reference,
            "payer_upi_id": payment.payer_upi_id,
        }
        for payment in payments
    ]


@app.get("/payments/{customer_id}", tags=["Payments"])
def get_customer_payments(customer_id: str, session: Session = Depends(get_session)):
    """Get all payments for a customer."""
    payments = session.exec(
        select(Payment).where(
            Payment.customer_id == customer_id,
            Payment.session_id == get_session_id(session),
        )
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


@app.get("/api/balance/{customer_id}", tags=["Payments"])
def get_customer_balance_api(customer_id: str, session: Session = Depends(get_session)):
    """Agent tool: 'How much does X owe?' — returns balance from DB only, never guessed."""
    service = PaymentService(session)
    try:
        return service.get_customer_balance(customer_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/daily-summary", tags=["Reports"])
def get_daily_summary(session: Session = Depends(get_session)):
    """Daily summary: orders, money received, khata outstanding, low-stock items."""
    from app.models import PaymentStatus
    from app.services import stock as stock_svc

    today = datetime.now(timezone.utc).date()
    orders_today = session.exec(
        select(Order).where(
            Order.session_id == get_session_id(session),
            Order.created_at >= datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
        )
    ).all()

    total_orders = len(orders_today)
    total_value = sum(float(o.total_value or 0) for o in orders_today)

    payments_today = session.exec(
        select(Payment).where(
            Payment.status == PaymentStatus.verified,
            Payment.session_id == get_session_id(session),
            Payment.created_at >= datetime(today.year, today.month, today.day, tzinfo=timezone.utc),
        )
    ).all()
    money_received = sum(float(p.amount) for p in payments_today)

    invoices = session.exec(
        select(Invoice)
        .join(Order, Invoice.order_id == Order.id)
        .where(Order.session_id == get_session_id(session))
    ).all()
    total_khata = sum(float(invoice.khata_amount or 0) for invoice in invoices)
    total_overdue = 0.0

    stock_data = stock_svc.get_stock_status(session)
    low_stock = [s for s in stock_data if s.get("status") in ("low", "critical")]

    return {
        "date": today.isoformat(),
        "orders": total_orders,
        "order_value": round(total_value, 2),
        "money_received": round(money_received, 2),
        "khata_outstanding": round(total_khata, 2),
        "overdue_amount": round(total_overdue, 2),
        "low_stock_count": len(low_stock),
        "low_stock_items": low_stock[:10],
    }

@app.post("/api/reminder/{customer_id}", tags=["Payments"])
def send_payment_reminder(
    customer_id: str,
    session: Session = Depends(get_session),
):
    """Generate a polite payment reminder in the customer's language."""
    service = PaymentService(session)
    try:
        balance = service.get_customer_balance(customer_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    name = balance["name"]
    outstanding = balance["outstanding"]
    overdue_days = balance["overdue_days"]
    language = balance["language"]

    # Compose the reminder from verified DB figures (never hard-coded text),
    # then guard it like every other customer-facing message.
    from app.pipeline import guard as guard_svc
    from app.pipeline import reply as reply_svc

    reply_text = reply_svc.compose_reminder_reply(
        customer_name=name,
        language=language,
        outstanding=outstanding,
        overdue_days=overdue_days,
    )

    guard_result = guard_svc.check(reply_text, order_context="ASK")
    if guard_result.blocked:
        reply_text = reply_svc.neutral_safe_reply(name, language)
        replacement_guard = guard_svc.check(reply_text, order_context="ASK")
        if replacement_guard.blocked:
            raise RuntimeError("Neutral guard replacement was blocked")

    audit_svc.log(
        session,
        "payment_reminder",
        order_id=None,
        input_summary=f"customer_id={customer_id}",
        output_summary=(
            f"Reminder composed for {name} "
            f"(outstanding Rs {outstanding:g}, overdue {overdue_days} days) "
            f"— guard={guard_result.verdict}"
        ),
        success=True,
    )

    return {
        "customer_id": customer_id,
        "name": name,
        "language": language,
        "outstanding": outstanding,
        "overdue_days": overdue_days,
        "message": reply_text,
        "guard_verdict": guard_result.verdict,
    }


@app.get("/api/invoice/{order_id}", tags=["Invoices"])
def get_invoice_pdf(
    order_id: str,
    session: Session = Depends(get_session),
):
    """Generate/download the invoice (chalan) PDF for an order.

    Every figure (order value, items, quantities, rates, payments, khata)
    is read from the database — nothing is hard-coded or guessed.
    """
    from app.services.invoice import InvoiceService

    if not _session_order(session, order_id):
        raise HTTPException(status_code=404, detail="Order not found")
    try:
        pdf_bytes = InvoiceService(session).generate_invoice_pdf(order_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="invoice_{order_id}.pdf"'},
    )


@app.post("/api/delivery/{order_id}/assign", tags=["Delivery"])
def assign_delivery_partner(
    order_id: str,
    partner: str,
    session: Session = Depends(get_session),
):
    """Assign a delivery partner to an order."""
    from app.services.delivery import DeliveryService
    if not _session_order(session, order_id):
        raise HTTPException(status_code=404, detail="Order not found")
    service = DeliveryService(session)
    try:
        delivery = service.assign_partner(order_id, partner)
        return {
            "order_id": order_id,
            "partner": delivery.partner,
            "status": delivery.status,
            "requested_at": delivery.requested_at.isoformat(),
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/api/delivery/{order_id}/status", tags=["Delivery"])
def update_delivery_status(
    order_id: str,
    status: str,
    session: Session = Depends(get_session),
):
    """Update delivery status: requested -> picked_up -> delivered."""
    from app.services.delivery import DeliveryService
    if not _session_order(session, order_id):
        raise HTTPException(status_code=404, detail="Order not found")
    service = DeliveryService(session)
    try:
        delivery = service.update_status(order_id, status)
        return {
            "order_id": order_id,
            "partner": delivery.partner,
            "status": delivery.status,
            "delivered_at": delivery.delivered_at.isoformat() if delivery.delivered_at else None,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/delivery/{order_id}", tags=["Delivery"])
def get_delivery_status(
    order_id: str,
    session: Session = Depends(get_session),
):
    """Get delivery status for an order."""
    from app.services.delivery import DeliveryService
    if not _session_order(session, order_id):
        raise HTTPException(status_code=404, detail="Order not found")
    service = DeliveryService(session)
    delivery = service.get_delivery(order_id)
    if not delivery:
        raise HTTPException(status_code=404, detail="No delivery found for order")
    return {
        "order_id": order_id,
        "partner": delivery.partner,
        "status": delivery.status,
        "requested_at": delivery.requested_at.isoformat() if delivery.requested_at else None,
        "delivered_at": delivery.delivered_at.isoformat() if delivery.delivered_at else None,
    }


# DISTRIBUTORS & RESTOCK MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/customers", tags=["Customers"])
def list_customers(session: Session = Depends(get_session)):
    """List all customers with computed available credit."""
    customers = session.exec(select(Customer).where(Customer.is_active == True)).all()  # noqa: E712
    return [
        {
            "id": c.id,
            "name": c.name,
            "aliases": c.get_aliases(),
            "phone": c.phone,
            "credit_limit": c.credit_limit,
            "outstanding": c.outstanding,
            "available_credit": c.available_credit(),
            "overdue_days": c.overdue_days,
            "overdue_amount": c.overdue_amount,
            "language": c.language,
            "is_active": c.is_active,
        }
        for c in customers
    ]


# DISTRIBUTORS & RESTOCK MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

@app.post("/distributors", tags=["Distributors"])
def add_distributor(
    name: str,
    phone: str,
    contact_person: Optional[str] = None,
    email: Optional[str] = None,
    lead_time_days: int = 2,
    min_order_qty: int = 100,
    reliability_score: int = 7,
    session: Session = Depends(get_session),
):
    """
    Add a new distributor/supplier.
    
    Args:
        name: Distributor company name
        phone: Contact phone number
        contact_person: Name of contact person
        email: Email address
        lead_time_days: Typical delivery time in days
        min_order_qty: Minimum order quantity
        reliability_score: 1-10 score for reliability
    """
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    dist = service.add_distributor(
        name=name,
        phone=phone,
        contact_person=contact_person,
        email=email,
        lead_time_days=lead_time_days,
        min_order_qty=min_order_qty,
        reliability_score=min(10, max(1, reliability_score)),
        is_active=True,
    )
    
    return {
        "id": dist.id,
        "name": dist.name,
        "phone": dist.phone,
        "contact_person": dist.contact_person,
        "email": dist.email,
        "lead_time_days": dist.lead_time_days,
        "min_order_qty": dist.min_order_qty,
        "reliability_score": dist.reliability_score,
        "is_active": dist.is_active,
    }


@app.get("/distributors", tags=["Distributors"])
def list_distributors(
    active_only: bool = True,
    session: Session = Depends(get_session),
):
    """List all distributors."""
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    distributors = service.get_all_distributors(active_only=active_only)
    
    return [
        {
            "id": d.id,
            "name": d.name,
            "phone": d.phone,
            "contact_person": d.contact_person,
            "email": d.email,
            "lead_time_days": d.lead_time_days,
            "min_order_qty": d.min_order_qty,
            "reliability_score": d.reliability_score,
            "is_active": d.is_active,
        }
        for d in distributors
    ]


@app.get("/distributors/{distributor_id}", tags=["Distributors"])
def get_distributor(distributor_id: int, session: Session = Depends(get_session)):
    """Get distributor details."""
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    dist = service.get_distributor(distributor_id)
    
    if not dist:
        raise HTTPException(status_code=404, detail="Distributor not found")
    
    return {
        "id": dist.id,
        "name": dist.name,
        "phone": dist.phone,
        "contact_person": dist.contact_person,
        "email": dist.email,
        "lead_time_days": dist.lead_time_days,
        "min_order_qty": dist.min_order_qty,
        "reliability_score": dist.reliability_score,
        "is_active": dist.is_active,
    }


@app.post("/distributors/{distributor_id}/products", tags=["Distributors"])
def add_supplier_product(
    distributor_id: int,
    sku: str,
    supplier_price: float,
    lead_time_days: Optional[int] = None,
    session: Session = Depends(get_session),
):
    """
    Add a product that this distributor supplies.
    
    Args:
        distributor_id: Distributor ID
        sku: Product SKU
        supplier_price: Price this distributor charges
        lead_time_days: Override distributor's default lead time for this product
    """
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    result = service.add_supplier_product(
        distributor_id=distributor_id,
        sku=sku,
        supplier_price=supplier_price,
        lead_time_days=lead_time_days,
    )
    
    if not result:
        raise HTTPException(status_code=404, detail="Distributor or SKU not found")
    
    return result


@app.post("/restock-orders", tags=["Restock Management"])
def create_restock_order(
    distributor_id: int,
    items: List[dict],  # [{"sku": "...", "qty": 100}, ...]
    session: Session = Depends(get_session),
):
    """
    Create a draft restock order to a distributor.
    
    Args:
        distributor_id: Distributor ID to order from
        items: List of items to order [{sku, qty}, ...]
    
    Returns:
        Restock order with status="draft"
    """
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    order = service.create_draft_restock_order(distributor_id, items)
    
    if not order:
        raise HTTPException(status_code=400, detail="Could not create restock order")
    
    return {
        "id": order.id,
        "distributor_id": order.distributor_id,
        "status": order.status,
        "total_cost": order.total_cost,
        "expected_delivery_date": order.expected_delivery_date.isoformat() if order.expected_delivery_date else None,
        "items": [
            {
                "sku": item.sku,
                "qty_ordered": item.qty_ordered,
                "unit_price": item.unit_price,
                "qty_received": item.qty_received,
            }
            for item in order.items
        ] if hasattr(order, 'items') else [],
    }


@app.get("/restock-orders", tags=["Restock Management"])
def list_restock_orders(
    status: Optional[str] = None,
    session: Session = Depends(get_session),
):
    """
    List restock orders (optionally filtered by status).
    Status: draft | approved | sent | received | cancelled
    """
    from app.services.distributor import DistributorService
    from app.models import RestockOrder
    
    stmt = select(RestockOrder).order_by(RestockOrder.created_at.desc())
    if status:
        stmt = stmt.where(RestockOrder.status == status)
    
    orders = session.exec(stmt).all()
    
    return [
        {
            "id": o.id,
            "distributor_id": o.distributor_id,
            "status": o.status,
            "total_cost": o.total_cost,
            "expected_delivery_date": o.expected_delivery_date.isoformat() if o.expected_delivery_date else None,
            "created_at": o.created_at.isoformat(),
            "approved_at": o.approved_at.isoformat() if o.approved_at else None,
        }
        for o in orders
    ]


@app.post("/restock-orders/{order_id}/approve", tags=["Restock Management"])
def approve_restock_order(
    order_id: int,
    approved_by: str = "admin",
    session: Session = Depends(get_session),
):
    """Approve a draft restock order."""
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    order = service.approve_restock_order(order_id)
    
    if not order:
        raise HTTPException(status_code=404, detail="Restock order not found")
    
    return {"id": order.id, "status": order.status}


@app.post("/restock-orders/{order_id}/send", tags=["Restock Management"])
def send_restock_order(
    order_id: int,
    session: Session = Depends(get_session),
):
    """
    Mark restock order as sent to distributor.
    (In real life, would generate PDF/email to send.)
    """
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    order = service.send_restock_order(order_id)
    
    if not order:
        raise HTTPException(status_code=404, detail="Restock order not found")
    
    return {"id": order.id, "status": order.status}


@app.post("/restock-orders/{order_id}/receive", tags=["Restock Management"])
def receive_restock_order(
    order_id: int,
    received_items: dict,  # {"SKU-001": 100, "SKU-002": 50, ...}
    session: Session = Depends(get_session),
):
    """
    Mark restock order as received and update stock.
    
    Args:
        order_id: Restock order ID
        received_items: Dict of {sku: qty_received, ...}
    """
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    order = service.receive_restock_order(order_id, received_items)
    
    if not order:
        raise HTTPException(status_code=404, detail="Restock order not found")
    
    return {
        "id": order.id,
        "status": order.status,
        "message": "Stock updated. Items added to inventory.",
    }


@app.post("/restock-orders/{order_id}/cancel", tags=["Restock Management"])
def cancel_restock_order(
    order_id: int,
    reason: Optional[str] = None,
    session: Session = Depends(get_session),
):
    """Cancel a restock order."""
    from app.services.distributor import DistributorService
    
    service = DistributorService(session)
    order = service.cancel_restock_order(order_id)
    
    if not order:
        raise HTTPException(status_code=404, detail="Restock order not found")
    
    return {"id": order.id, "status": order.status}





# ══════════════════════════════════════════════════════════════════════════════
# AUDIT LOG
# ══════════════════════════════════════════════════════════════════════════════

@app.get("/audit", tags=["Audit"])
def get_audit(
    order_id: Optional[str] = None,
    step: Optional[str] = None,
    limit: int = 100,
    session: Session = Depends(get_session),
):
    stmt = (
        select(AuditEntry)
        .where(AuditEntry.session_id == get_session_id(session))
        .order_by(AuditEntry.created_at.desc())
    )
    if order_id:
        stmt = stmt.where(AuditEntry.order_id == order_id)
    if step:
        stmt = stmt.where(AuditEntry.step == step)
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
            "large_order_limit": s.LARGE_ORDER_LIMIT,
        },
        "approval": {
            "large_order_limit": s.LARGE_ORDER_LIMIT,
            "delivery_partner": s.DELIVERY_PARTNER,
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

