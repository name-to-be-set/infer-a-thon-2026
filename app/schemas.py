"""
schemas.py — Pydantic request/response shapes for FastAPI endpoints.
These are what the API sends and receives (not the DB tables).
"""

from pydantic import BaseModel, Field
from typing import Optional, List, Any
from datetime import datetime
from enum import Enum


# ── Inbound message from buyer (or simulator) ─────────────────────────────────

class InboundMessage(BaseModel):
    buyer_id: Optional[str] = None           # known customer id, optional
    buyer_raw: Optional[str] = None          # raw name from message
    type: str = "text"                       # text | voice | image | pdf
    content: Optional[str] = None           # text content if type=text
    # For file uploads (voice/image/pdf), content is handled via multipart

    class Config:
        json_schema_extra = {
            "example": {
                "buyer_raw": "Sharma ji",
                "type": "text",
                "content": "bhaiya Maggi 12 wala box 5 bhej dena kal"
            }
        }


# ── Message received response ─────────────────────────────────────────────────

class MessageReceived(BaseModel):
    message_id: str
    order_id: Optional[str] = None
    status: str
    message: str = "Processing started"


# ── Item in an order ──────────────────────────────────────────────────────────

class OrderItemOut(BaseModel):
    id: int
    raw_text: str
    sku: Optional[str]
    name: Optional[str]
    qty_requested: float
    qty_filled: float
    qty_pending: float
    unit: Optional[str]
    unit_price: Optional[float]
    match_score: Optional[float]
    alternatives: List[dict]
    item_status: str


# ── Full order detail ─────────────────────────────────────────────────────────

class OrderOut(BaseModel):
    id: str
    source_type: str
    source_language: str
    buyer_raw: Optional[str]
    customer_id: Optional[str]
    customer_match_score: Optional[float]
    status: str
    decision: Optional[str]
    decision_reasons: List[str]
    needs_approval: bool
    approval_state: str
    total_value: Optional[float]
    requested_date: Optional[datetime]
    cancelled_reason: Optional[str]
    cancelled_at: Optional[datetime]
    cancelled_by: Optional[str]
    created_at: datetime
    updated_at: datetime
    items: List[OrderItemOut] = []


# ── Approval action ───────────────────────────────────────────────────────────

class ApprovalAction(BaseModel):
    action: str                              # approve | reject | edit
    approved_by: str = "owner"
    edit_note: Optional[str] = None
    rejection_reason: Optional[str] = None


# ── Stock operations ──────────────────────────────────────────────────────────

class RestockRequest(BaseModel):
    quantity: int = Field(..., gt=0)
    supplier: Optional[str] = None
    notes: Optional[str] = None

    class Config:
        json_schema_extra = {
            "example": {
                "quantity": 50,
                "supplier": "Hindustan Unilever",
                "notes": "Regular monthly delivery"
            }
        }


class StockAdjustment(BaseModel):
    quantity_change: int                     # positive or negative
    reason: str


class CatalogueItemOut(BaseModel):
    sku: str
    name: str
    aliases: List[str]
    unit: str
    pack_size: Optional[int]
    price: float
    stock: int
    low_stock_threshold: int
    is_active: bool
    available: int                           # stock - reserved
    status: str                              # ok | low | critical


# ── Customer / due record ─────────────────────────────────────────────────────

class CustomerOut(BaseModel):
    id: str
    name: str
    aliases: List[str]
    phone: Optional[str]
    credit_limit: float
    outstanding: float
    overdue_days: int
    overdue_amount: float
    available_credit: float
    language: str
    is_active: bool


class PaymentOut(BaseModel):
    id: int
    customer_id: str
    order_id: Optional[str]
    date: datetime
    due_date: Optional[datetime]
    amount: float
    amount_received: float
    mode: str
    status: str
    reference: Optional[str]
    notes: Optional[str]


# ── Audit entry ───────────────────────────────────────────────────────────────

class AuditEntryOut(BaseModel):
    id: int
    order_id: Optional[str]
    step: str
    input_summary: Optional[str]
    output_summary: Optional[str]
    model_used: Optional[str]
    latency_ms: Optional[int]
    cost_usd: Optional[float]
    success: bool
    error_message: Optional[str]
    created_at: datetime


# ── Eval results ──────────────────────────────────────────────────────────────

class EvalResult(BaseModel):
    total_cases: int
    match_accuracy: float
    extraction_accuracy: float
    decision_accuracy: float
    ask_hold_correctness: float
    with_reranker: float
    without_reranker: float
    details: List[dict]
