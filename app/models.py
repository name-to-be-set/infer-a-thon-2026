"""
models.py — SQLModel table definitions (database schema).
Every table that gets stored in SQLite is defined here.
"""

from sqlmodel import SQLModel, Field, Relationship
from typing import Optional, List
from datetime import datetime, timezone
from enum import Enum
import json


# ── Enums ─────────────────────────────────────────────────────────────────────

class MessageType(str, Enum):
    text = "text"
    voice = "voice"
    image = "image"
    pdf = "pdf"
    payment_export = "payment_export"


class OrderStatus(str, Enum):
    received = "received"
    quoted = "quoted"
    awaiting_payment = "awaiting_payment"
    payment_verified = "payment_verified"
    delivery_requested = "delivery_requested"
    delivered = "delivered"
    reading = "reading"
    extracting = "extracting"
    matching = "matching"
    deciding = "deciding"
    awaiting_approval = "awaiting_approval"
    approved = "approved"
    partially_filled = "partially_filled"
    rejected = "rejected"
    cancelled = "cancelled"
    on_hold = "on_hold"
    asking = "asking"
    completed = "completed"


class DecisionStatus(str, Enum):
    ACCEPT = "ACCEPT"
    PARTIAL = "PARTIAL"
    HOLD = "HOLD"
    ASK = "ASK"
    NO_MATCH = "NO_MATCH"


class PaymentStatus(str, Enum):
    pending = "pending"
    received = "received"
    verified = "verified"
    rejected = "rejected"
    overdue = "overdue"
    partial = "partial"


class StockEventType(str, Enum):
    restock = "restock"
    reserved = "reserved"
    released = "released"
    sold = "sold"
    adjustment = "adjustment"
    low_stock_alert = "low_stock_alert"


class ApprovalState(str, Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    edited = "edited"


class CancelledReason(str, Enum):
    stock_unavailable = "stock_unavailable"
    buyer_request = "buyer_request"
    credit_blocked = "credit_blocked"
    duplicate = "duplicate"
    no_response = "no_response"
    other = "other"


# ── Catalogue ─────────────────────────────────────────────────────────────────

class Catalogue(SQLModel, table=True):
    __tablename__ = "catalogue"
    sku: str = Field(primary_key=True)
    id: Optional[int] = Field(default=None, unique=True)
    name: str
    aliases: str = Field(default="[]")           # JSON list of alternate names
    unit: str = Field(default="unit")
    pack_size: Optional[int] = None
    price: float
    unit_price: float = Field(default=0.0)
    stock: int = Field(default=0)
    stock_qty: int = Field(default=0)
    low_stock_threshold: int = Field(default=5)
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def get_aliases(self) -> List[str]:
        return json.loads(self.aliases)


# ── Customers ─────────────────────────────────────────────────────────────────

class Customer(SQLModel, table=True):
    __tablename__ = "customers"
    id: str = Field(primary_key=True)
    name: str
    aliases: str = Field(default="[]")           # JSON list of alternate names/shop names
    phone: Optional[str] = None
    credit_limit: float = Field(default=10000.0)
    outstanding: float = Field(default=0.0)
    khata_balance: float = Field(default=0.0)
    overdue_days: int = Field(default=0)
    overdue_amount: float = Field(default=0.0)
    language: str = Field(default="hi-en")
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def available_credit(self) -> float:
        return self.credit_limit - self.outstanding

    def get_aliases(self) -> List[str]:
        return json.loads(self.aliases)


# ── Payments ──────────────────────────────────────────────────────────────────

class Payment(SQLModel, table=True):
    __tablename__ = "payments"
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: str = Field(default="")
    customer_id: str = Field(foreign_key="customers.id")
    order_id: Optional[str] = None
    date: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    due_date: Optional[datetime] = None
    amount: float
    amount_received: float = Field(default=0.0)
    mode: str = Field(default="unknown")          # UPI, cash, bank
    method: str = Field(default="unknown")
    status: PaymentStatus = Field(default=PaymentStatus.pending)
    reference: Optional[str] = None               # UPI transaction ref
    payer_upi_id: Optional[str] = None
    proof_image: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ── Orders ────────────────────────────────────────────────────────────────────

class Order(SQLModel, table=True):
    __tablename__ = "orders"
    id: str = Field(primary_key=True)             # e.g. ORD-0007
    session_id: str = Field(default="")
    message_id: Optional[str] = None
    source_type: MessageType = Field(default=MessageType.text)
    source_language: str = Field(default="hi-en")
    raw_text: Optional[str] = None
    buyer_raw: Optional[str] = None
    customer_id: Optional[str] = None
    customer_match_score: Optional[float] = None
    status: OrderStatus = Field(default=OrderStatus.received)
    decision: Optional[str] = None                # DecisionStatus value
    decision_reasons: str = Field(default="[]")   # JSON list of reason strings
    needs_approval: bool = Field(default=False)
    approval_state: ApprovalState = Field(default=ApprovalState.pending)
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    khata_approved_by: Optional[str] = None  # shopkeeper override for a khata remainder
    total_value: Optional[float] = None
    total: Optional[float] = None
    requested_date: Optional[datetime] = None
    cancelled_reason: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    cancelled_by: Optional[str] = None
    message_hash: Optional[str] = None            # For duplicate detection
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def get_reasons(self) -> List[str]:
        return json.loads(self.decision_reasons)


# ── Order Items ───────────────────────────────────────────────────────────────

class OrderItem(SQLModel, table=True):
    __tablename__ = "order_items"
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: str = Field(foreign_key="orders.id")
    raw_text: str                                  # What buyer said
    sku: Optional[str] = None                      # Matched SKU
    product_id: Optional[int] = Field(default=None, foreign_key="catalogue.id")
    name: Optional[str] = None                     # Product name from catalogue
    qty_requested: float = Field(default=0)
    qty: Optional[float] = None
    line_total: Optional[float] = None
    qty_filled: float = Field(default=0)
    qty_pending: float = Field(default=0)
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    match_score: Optional[float] = None
    alternatives: str = Field(default="[]")       # JSON list of {sku, score}
    item_status: str = Field(default="pending")   # matched|no_match|ask|pending
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def get_alternatives(self):
        return json.loads(self.alternatives)


# ── Stock Events ──────────────────────────────────────────────────────────────

class StockEvent(SQLModel, table=True):
    __tablename__ = "stock_events"
    id: Optional[int] = Field(default=None, primary_key=True)
    sku: str = Field(default="", foreign_key="catalogue.sku")
    event_type: StockEventType
    quantity_change: int                           # positive = added, negative = removed
    quantity_after: int                            # stock level after the event
    order_id: Optional[str] = None                # linked order if applicable
    supplier: Optional[str] = None                # for restock events
    notes: Optional[str] = None
    created_by: str = Field(default="system")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ── Outbound Messages ─────────────────────────────────────────────────────────

class OutboundMessage(SQLModel, table=True):
    __tablename__ = "messages"
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: str = Field(foreign_key="orders.id")
    to_customer: str
    language: str = Field(default="hi-en")
    text: str
    guard_model: Optional[str] = None
    guard_verdict: Optional[str] = None           # pass / fail
    guard_prob_unsafe: Optional[float] = None
    commits_money: bool = Field(default=False)
    release_state: str = Field(default="after_approval")  # after_approval / immediate
    sent_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ── Audit Log ─────────────────────────────────────────────────────────────────

class AuditEntry(SQLModel, table=True):
    __tablename__ = "audit"
    id: Optional[int] = Field(default=None, primary_key=True)
    session_id: str = Field(default="")
    time: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    actor: str = Field(default="agent")
    action: str = Field(default="pipeline_step")
    details: Optional[str] = None
    order_id: Optional[str] = None
    message_id: Optional[str] = None
    step: str                                     # ingest|read|understand|extract|match|decide|reply|guard
    input_summary: Optional[str] = None
    output_summary: Optional[str] = None
    model_used: Optional[str] = None
    latency_ms: Optional[int] = None
    cost_usd: Optional[float] = None
    success: bool = Field(default=True)
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Incoming(SQLModel, table=True):
    __tablename__ = "incoming"
    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="catalogue.id")
    qty: int
    expected_date: datetime
    supplier: Optional[str] = None


class Invoice(SQLModel, table=True):
    __tablename__ = "invoices"
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: str = Field(foreign_key="orders.id")
    total: float
    paid_amount: float = Field(default=0.0)
    khata_amount: float = Field(default=0.0)
    status: str = Field(default="pending")
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Delivery(SQLModel, table=True):
    __tablename__ = "deliveries"
    id: Optional[int] = Field(default=None, primary_key=True)
    order_id: str = Field(foreign_key="orders.id")
    partner: str
    status: str = Field(default="requested")
    requested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    delivered_at: Optional[datetime] = None


# ── Eval Labels ───────────────────────────────────────────────────────────────

class EvalLabel(SQLModel, table=True):
    __tablename__ = "eval_labels"
    id: Optional[int] = Field(default=None, primary_key=True)
    input_text: str
    input_type: MessageType = Field(default=MessageType.text)
    expected_decision: str
    expected_items: str = Field(default="[]")     # JSON
    expected_buyer: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ── Distributors / Suppliers ──────────────────────────────────────────────────

class Distributor(SQLModel, table=True):
    __tablename__ = "distributors"
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    contact_person: Optional[str] = None
    phone: str
    email: Optional[str] = None
    address: Optional[str] = None
    lead_time_days: int = Field(default=2)
    min_order_qty: float = Field(default=10)
    is_active: bool = Field(default=True)
    reliability_score: int = Field(default=5)      # 1-10 scale
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DistributorProduct(SQLModel, table=True):
    __tablename__ = "distributor_products"
    id: Optional[int] = Field(default=None, primary_key=True)
    distributor_id: int = Field(foreign_key="distributors.id")
    sku: str = Field(foreign_key="catalogue.sku")
    supplier_price: float
    min_order_qty: Optional[float] = None
    lead_time_days: Optional[int] = None
    last_ordered_date: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RestockOrderStatus(str, Enum):
    draft = "draft"
    approved = "approved"
    sent = "sent"
    received = "received"
    cancelled = "cancelled"


class RestockOrder(SQLModel, table=True):
    __tablename__ = "restock_orders"
    id: Optional[int] = Field(default=None, primary_key=True)
    distributor_id: int = Field(foreign_key="distributors.id")
    created_by_user_id: Optional[str] = None
    status: RestockOrderStatus = Field(default=RestockOrderStatus.draft)
    total_items_ordered: int = Field(default=0)
    total_cost: float = Field(default=0.0)
    expected_delivery_date: Optional[datetime] = None
    actual_delivery_date: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    approved_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None
    received_at: Optional[datetime] = None
    notes: Optional[str] = None


class RestockItem(SQLModel, table=True):
    __tablename__ = "restock_items"
    id: Optional[int] = Field(default=None, primary_key=True)
    restock_order_id: int = Field(foreign_key="restock_orders.id")
    sku: str = Field(foreign_key="catalogue.sku")
    qty_ordered: float
    qty_received: float = Field(default=0)
    unit_price: float
    line_total: float = Field(default=0.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


