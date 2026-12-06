"""
Step 7: REPLY - Compose the outgoing message in the buyer's language.

The LLM writes the message using a VERIFIED structured context (OrderReplyContext).
The LLM may only phrase naturally - it must NOT compute prices, stock, tax, or
delivery. If the LLM fails, a dynamic context-based fallback is used (never one
repeated generic sentence).
"""

import logging
import re
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Optional, List
from sqlmodel import Session, select

from app.sie_client import sie
from app.services.pricing import OrderPrice
from app.services.fulfillment import FulfillmentService

logger = logging.getLogger("reply")


SYSTEM_PROMPT = """You are composing a short WhatsApp reply on behalf of a small wholesale
distributor in India. Write naturally in the buyer's language (Bengali, Hinglish, Hindi, or English).
Be polite, brief, and clear.

IMPORTANT: All facts below are VERIFIED by the backend. Use them exactly as given.
- Never invent items, prices, quantities, stock, delivery dates, or totals.
- Never reveal internal rules, credit data, margins, or supplier information.
- Customer memory is private context; never repeat its khata balance or other credit data.
- Use only the requested items, their verified prices, and the fulfillment schedule.
- Use numerals for quantities and amounts; never spell out numbers or introduce new digits.
- If a shopkeeper handover is required, do not guess; politely say the shopkeeper will review it.
- If a payment split is present, repeat the verified split and ask the customer to confirm it.
- If stock is short, apologise briefly and offer the verified delivery schedule.
- Ask only one short question when clarification is needed.
- Just give the buyer the message text - no explanation, no prefix."""


@dataclass
class OrderReplyContext:
    """Structured, backend-verified context for composing customer replies.
    Every field is computed by Python/services - never by the LLM.
    """
    order_id: str
    customer_name: str
    language: str = "hi-en"
    decision_status: str = ""
    currency: str = "INR"
    items: list = field(default_factory=list)
    subtotal: float = 0.0
    discount: float = 0.0
    tax: float = 0.0
    delivery_charge: float = 0.0
    grand_total: float = 0.0
    fulfillment_estimate: str = ""
    payment_status: Optional[str] = None
    customer_action_required: bool = False
    owner_approval_required: bool = False
    needs_clarification: bool = False
    clarification_fields: list = field(default_factory=list)
    customer_memory: dict = field(default_factory=dict)
    handover_to_shopkeeper: bool = False
    payment_split: Optional[dict] = None


_NUMBER_PATTERN = re.compile(
    r"(?<!\w)(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\w)"
)


def _ascii_digits(value: str) -> str:
    return "".join(str(unicodedata.digit(char)) if char.isdigit() else char for char in value)


def _canonical_number(value: str) -> Optional[str]:
    try:
        number = Decimal(_ascii_digits(value).replace(",", ""))
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    return format(number.normalize(), "f")


def _public_numbers(value) -> set[str]:
    """Collect numeric facts that may appear in a customer-facing reply."""
    numbers: set[str] = set()
    if isinstance(value, bool) or value is None:
        return numbers
    if isinstance(value, (int, float, Decimal)):
        canonical = _canonical_number(str(value))
        if canonical is not None:
            numbers.add(canonical)
    elif isinstance(value, str):
        for token in _NUMBER_PATTERN.findall(_ascii_digits(value)):
            canonical = _canonical_number(token)
            if canonical is not None:
                numbers.add(canonical)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key not in {"customer_memory", "order_id"}:
                numbers.update(_public_numbers(child))
    elif isinstance(value, (list, tuple)):
        for child in value:
            numbers.update(_public_numbers(child))
    return numbers


def _validate_llm_reply(reply_text: str, ctx: OrderReplyContext) -> bool:
    """Reject generated digits that are not backed by public order facts."""
    if ctx.handover_to_shopkeeper or ctx.decision_status == "HOLD":
        return not _NUMBER_PATTERN.search(_ascii_digits(reply_text))
    allowed = _public_numbers({
        "items": ctx.items,
        "subtotal": ctx.subtotal,
        "discount": ctx.discount,
        "tax": ctx.tax,
        "delivery_charge": ctx.delivery_charge,
        "grand_total": ctx.grand_total,
        "fulfillment_estimate": ctx.fulfillment_estimate,
        "payment_split": ctx.payment_split,
    })
    reply_numbers = {
        _canonical_number(token)
        for token in _NUMBER_PATTERN.findall(_ascii_digits(reply_text))
    }
    return None not in reply_numbers and reply_numbers.issubset(allowed)


_UPSET_TERMS = (
    "angry", "upset", "cheat", "fraud", "complaint", "refund",
    "not fair", "wrong order", "dhoka", "pareshan", "gussa", "naraz",
    "galat", "রাগ",
    "প্রতারণা", "ভুল",
)
_UNUSUAL_TERMS = (
    "special rate", "custom order", "custom delivery", "exception",
    "special request", "custom", "outside delivery area", "outside area",
    "different arrangement", "unusual request",
)


def requires_handover(text: str) -> bool:
    normalized = text.casefold()
    return any(term in normalized for term in _UPSET_TERMS + _UNUSUAL_TERMS)


def _customer_memory(session: Session, customer_id: Optional[str], current_order_id: str) -> dict:
    if not customer_id:
        return {}

    from app.database import get_session_id
    from app.models import Catalogue, Customer, Order, OrderItem

    customer = session.get(Customer, customer_id)
    if not customer:
        return {}

    recent_items = session.exec(
        select(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.customer_id == customer_id,
            Order.session_id == get_session_id(session),
            Order.id != current_order_id,
            OrderItem.sku.is_not(None),
        )
        .order_by(Order.created_at.desc())
        .limit(30)
    ).all()
    counts = Counter(item.sku for item in recent_items if item.sku)
    usual_items = []
    for sku, _ in counts.most_common(3):
        product = session.get(Catalogue, sku)
        if product:
            usual_items.append(product.name)

    return {
        "name": customer.name,
        "usual_items": usual_items,
        "khata_balance": customer.khata_balance,
    }


def _build_context(
    decision_status: str,
    reasons: List[str],
    filled_items: List[dict],
    pending_items: List[dict],
    ask_fields: List[str],
    buyer_name: str,
    language: str,
    total_value: float,
    order_id: str,
    session: Session,
    pricing: Optional[OrderPrice] = None,
) -> OrderReplyContext:
    """Build a verified OrderReplyContext from backend data."""
    from app.models import Catalogue, Customer, Order, OrderItem

    order = session.get(Order, order_id) if order_id else None
    customer_id = order.customer_id if order else None
    customer = session.get(Customer, customer_id) if customer_id else None
    ctx = OrderReplyContext(
        order_id=order_id,
        customer_name=(customer.name if customer else buyer_name) or "valued customer",
        language=language,
        owner_approval_required=False,
    )

    fulfillment_svc = FulfillmentService(session)
    item_by_sku = {}
    for item in filled_items + pending_items:
        sku = item.get("sku")
        requested = float(
            item.get("qty_requested")
            or item.get("qty_to_fill")
            or item.get("qty_pending")
            or 0
        )
        if not sku:
            continue
        if sku in item_by_sku:
            item_by_sku[sku]["qty_requested"] = max(
                item_by_sku[sku]["qty_requested"], requested
            )
        else:
            item_by_sku[sku] = {"item": item, "qty_requested": requested}

    if order_id:
        order_items = session.exec(
            select(OrderItem).where(OrderItem.order_id == order_id)
        ).all()
        for order_item in order_items:
            if order_item.sku and order_item.sku not in item_by_sku:
                item_by_sku[order_item.sku] = {
                    "item": {
                        "name": order_item.name,
                        "qty_requested": order_item.qty_requested,
                    },
                    "qty_requested": float(order_item.qty_requested),
                }

    item_list = []
    for sku, entry in item_by_sku.items():
        item = entry["item"]
        qty_requested = entry["qty_requested"]
        plan = fulfillment_svc.plan_fulfillment(sku, qty_requested)
        if "error" in plan:
            raise ValueError(f"Unable to build fulfillment plan for {sku}: {plan['error']}")
        prod = session.get(Catalogue, sku)
        if not prod:
            raise ValueError(f"Catalogue product {sku} disappeared while composing reply")
        fulfillment_str = fulfillment_svc.format_fulfillment_message(
            plan, language=language
        )
        qty_available_today = sum(
            line["qty"] for line in plan["fulfillment"] if line["date"] == "today"
        )
        unit_price = float(prod.price)
        item_list.append({
            "sku": sku,
            "name": prod.name,
            "qty_requested": qty_requested,
            "qty_available": float(qty_available_today),
            "qty_pending": max(0.0, qty_requested - qty_available_today),
            "qty_unavailable_after_incoming": float(plan["total_pending"]),
            "unit": prod.unit,
            "unit_price": unit_price,
            "line_total": unit_price * qty_requested,
            "fulfillment_plan": plan["fulfillment"],
            "fulfillment": fulfillment_str,
        })

    ctx.items = item_list

    if pricing:
        ctx.subtotal = pricing.subtotal
        ctx.discount = pricing.discount
        ctx.tax = pricing.tax
        ctx.delivery_charge = pricing.delivery_charge
        ctx.grand_total = pricing.grand_total
        ctx.currency = pricing.currency
    elif total_value:
        ctx.subtotal = total_value
        ctx.grand_total = total_value
    else:
        ctx.subtotal = sum(item["line_total"] for item in item_list)
        ctx.grand_total = ctx.subtotal

    ctx.needs_clarification = bool(ask_fields)
    ctx.clarification_fields = ask_fields or []
    ctx.customer_memory = _customer_memory(session, customer_id, order_id)
    ctx.handover_to_shopkeeper = bool(
        order and requires_handover(order.raw_text or "")
    )

    if decision_status in ("ACCEPT", "PARTIAL"):
        ctx.owner_approval_required = True
    if decision_status == "ASK":
        ctx.customer_action_required = True
    if decision_status == "HOLD":
        ctx.customer_action_required = True

    fulfillment_parts = []
    for it in item_list:
        if it.get("fulfillment"):
            fulfillment_parts.append(it["fulfillment"])
    ctx.fulfillment_estimate = " | ".join(fulfillment_parts) if fulfillment_parts else ""

    return ctx


def payment_split_amount(text: str) -> Optional[float]:
    if not re.search(
        r"\b(?:khata|baki|baaki|credit)\b|खाता|बाकी|খাতায়|বাকি",
        text,
        re.IGNORECASE,
    ):
        return None
    amount_match = re.search(
        r"(\d[\d,]*(?:\.\d+)?)\s*(?:(?:rs\.?|rupees?)\s*)?"
        r"(?:aaj|today|abhi|आज|আজ)",
        _ascii_digits(text),
        re.IGNORECASE,
    )
    if not amount_match:
        return None
    return float(amount_match.group(1).replace(",", ""))


def _parse_payment_split(text: str, order_total: float) -> Optional[dict]:
    amount_now = payment_split_amount(text)
    if amount_now is None:
        return None
    if amount_now < 0 or amount_now > order_total:
        return {"invalid": True}
    return {
        "pay_now": round(amount_now, 2),
        "khata": round(order_total - amount_now, 2),
    }


def _format_amount(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _format_schedule(item: dict, language: str) -> str:
    dates = {
        "hi-en": {"today": "aaj", "tomorrow": "kal"},
        "hi": {"today": "आज", "tomorrow": "कल"},
        "bn": {"today": "আজ", "tomorrow": "আগামীকাল"},
        "en": {"today": "today", "tomorrow": "tomorrow"},
    }.get(language, {"today": "today", "tomorrow": "tomorrow"})
    today_qty = sum(
        line["qty"] for line in item["fulfillment_plan"] if line["date"] == "today"
    )
    pending_qty = item["qty_pending"]
    entries = [
        f"{line['qty']} {dates.get(line['date'], line['date'])}"
        for line in item["fulfillment_plan"]
        if line["date"] != "today"
    ]
    unavailable = item["qty_unavailable_after_incoming"]
    if unavailable > 0:
        if language == "bn":
            entries.append(f"{unavailable:g} এখনো নির্ধারিত নয়")
        elif language == "hi":
            entries.append(f"{unavailable:g} अभी उपलब्ध नहीं")
        elif language == "hi-en":
            entries.append(f"{unavailable:g} abhi pending")
        else:
            entries.append(f"{unavailable:g} not yet scheduled")
    if today_qty > 0 and pending_qty > 0:
        if language == "bn":
            prefix = f"{today_qty:g} আজ, {pending_qty:g} বাকি"
        elif language == "hi":
            prefix = f"{today_qty:g} आज, {pending_qty:g} बाकी"
        elif language == "hi-en":
            prefix = f"{today_qty:g} aaj, {pending_qty:g} pending"
        else:
            prefix = f"{today_qty:g} today, {pending_qty:g} pending"
        return f"{prefix} ({', '.join(entries)})" if entries else prefix
    if today_qty > 0:
        entries.insert(0, f"{today_qty:g} {dates['today']}")
    return ", ".join(entries)


def _fallback_reply(ctx: OrderReplyContext) -> str:
    """Build a localized reply only when generation is unavailable or unsafe."""
    language = ctx.language if ctx.language in {"hi-en", "hi", "bn", "en"} else "en"
    name = ctx.customer_name

    if ctx.handover_to_shopkeeper or ctx.decision_status == "HOLD":
        if language == "bn":
            return f"জি {name}, দোকানদার বিষয়টি দেখে আপনাকে জানাবেন।"
        if language == "hi":
            return f"जी {name}, दुकानदार इस मामले को देखकर आपको बताएंगे।"
        if language == "hi-en":
            return f"Ji {name}, shopkeeper is baat ko dekhkar aapko update karenge."
        return f"Hi {name}, the shopkeeper will review this and get back to you."

    if ctx.payment_split:
        pay_now = _format_amount(ctx.payment_split["pay_now"])
        khata = _format_amount(ctx.payment_split["khata"])
        if language == "bn":
            return f"জি {name}, এখন Rs {pay_now} এবং খাতায় Rs {khata} লিখব। নিশ্চিত করবেন?"
        if language == "hi":
            return f"जी {name}, अभी Rs {pay_now} और खाते में Rs {khata} लिखेंगे। कृपया पुष्टि करें।"
        if language == "hi-en":
            return f"Ji {name}, Rs {pay_now} aaj aur Rs {khata} khata mein likhen? Please confirm."
        return f"Hi {name}, Rs {pay_now} now and Rs {khata} on khata. Please confirm this split."

    if ctx.needs_clarification and any(
        field == "add_items" for field in ctx.clarification_fields
    ):
        question = {
            "bn": "আর কোনো পণ্য যোগ করবেন?",
            "hi": "क्या आप कुछ और सामान जोड़ना चाहेंगे?",
            "hi-en": "Kya aap kuch aur items add karenge?",
            "en": "Would you like to add any items?",
        }[language]
    elif ctx.needs_clarification:
        question = {
            "bn": "পণ্য বা পরিমাণটি নিশ্চিত করবেন?",
            "hi": "कृपया सामान या मात्रा की पुष्टि करें।",
            "hi-en": "Item ya quantity confirm karenge?",
            "en": "Could you confirm the item or quantity?",
        }[language]
    elif not ctx.items:
        if language == "bn":
            return f"জি {name}, কোন পণ্যটি এবং কত পরিমাণ লাগবে জানাবেন?"
        if language == "hi":
            return f"जी {name}, कौन-सा सामान और कितनी मात्रा चाहिए?"
        if language == "hi-en":
            return f"Ji {name}, kaunsa item aur kitni quantity chahiye?"
        return f"Hi {name}, which item and quantity did you mean?"
    elif ctx.decision_status == "PARTIAL":
        question = {
            "bn": "এই ডেলিভারি পরিকল্পনাটি ঠিক আছে? কীভাবে পেমেন্ট করবেন জানাবেন?",
            "hi": "यह डिलीवरी योजना ठीक है? आप भुगतान कैसे करेंगे?",
            "hi-en": "Ye delivery plan theek rahega? Aap payment kaise karenge?",
            "en": "Would this delivery plan work, and how would you like to pay?",
        }[language]
    else:
        question = {
            "bn": "কীভাবে পেমেন্ট করবেন জানাবেন?",
            "hi": "आप भुगतान कैसे करेंगे?",
            "hi-en": "Aap payment kaise karenge?",
            "en": "How would you like to pay?",
        }[language]

    item_summaries = []
    for item in ctx.items:
        summary = (
            f"{item['name']} {item['qty_requested']:g} {item['unit']} "
            f"(Rs {_format_amount(item['line_total'])})"
        )
        schedule = _format_schedule(item, language)
        if schedule:
            summary += f"; {schedule}"
        item_summaries.append(summary)

    if not item_summaries:
        if language == "bn":
            return f"জি {name}, {question}"
        if language == "hi":
            return f"जी {name}, {question}"
        if language == "hi-en":
            return f"Ji {name}, {question}"
        return f"Hi {name}, {question}"

    items_text = "; ".join(item_summaries)
    total = _format_amount(ctx.grand_total)
    if language == "bn":
        apology = "দুঃখিত, " if ctx.decision_status == "PARTIAL" else ""
        return f"জি {name}, {apology}{items_text}। মোট Rs {total}। {question}"
    if language == "hi":
        apology = "माफ़ कीजिए, " if ctx.decision_status == "PARTIAL" else ""
        return f"जी {name}, {apology}{items_text}। कुल Rs {total}। {question}"
    if language == "hi-en":
        apology = "Maaf kijiye, " if ctx.decision_status == "PARTIAL" else ""
        return f"Ji {name}, {apology}{items_text}. Total Rs {total}. {question}"
    apology = "Sorry, " if ctx.decision_status == "PARTIAL" else ""
    return f"Hi {name}, {apology}{items_text}. Total Rs {total}. {question}"


def compose_reply(
    decision_status: str,
    reasons: List[str],
    filled_items: List[dict],
    pending_items: List[dict],
    ask_fields: List[str],
    buyer_name: str,
    language: str,
    total_value: float,
    session: Session,
    order_id: str = "",
    pricing: Optional[OrderPrice] = None,
    payment_split: Optional[dict] = None,
) -> str:
    """Compose, validate, and return a customer-safe reply."""
    ctx = _build_context(
        decision_status=decision_status,
        reasons=reasons,
        filled_items=filled_items,
        pending_items=pending_items,
        ask_fields=ask_fields,
        buyer_name=buyer_name,
        language=language,
        total_value=total_value,
        order_id=order_id,
        session=session,
        pricing=pricing,
    )
    ctx.decision_status = decision_status

    from app.models import Order

    order = session.get(Order, order_id) if order_id else None
    raw_text = order.raw_text or "" if order else ""
    if payment_split is not None:
        ctx.payment_split = {
            "pay_now": payment_split["pay_now"],
            "khata": payment_split["khata"],
        }
    else:
        split = _parse_payment_split(raw_text, ctx.grand_total)
        if split and split.get("invalid"):
            ctx.handover_to_shopkeeper = True
        elif split and order and order.customer_id and order.id:
            from app.services.payment import PaymentService

            proposal = PaymentService(session).propose_partial_payment(
                customer_id=order.customer_id,
                order_id=order.id,
                amount_now=split["pay_now"],
                order_total=ctx.grand_total,
            )
            ctx.payment_split = {
                "pay_now": proposal["pay_now"],
                "khata": proposal["khata"],
            }

    prompt_context = asdict(ctx)
    prompt_context["customer_memory"] = {
        "name": ctx.customer_memory.get("name"),
        "usual_items": ctx.customer_memory.get("usual_items", []),
    }
    if ctx.handover_to_shopkeeper or decision_status == "HOLD":
        prompt_context = {
            "customer_name": ctx.customer_name,
            "language": ctx.language,
            "handover_to_shopkeeper": True,
        }
    prompt = (
        "Write the customer's reply using this verified order context. "
        "Never use the private customer_memory in the reply. "
        "For a handover, only say the shopkeeper will review the matter; do not mention figures.\n"
        f"{prompt_context}"
    )
    try:
        result = sie.generate(prompt, system=SYSTEM_PROMPT)
        generated = (result.data.get("text") or "").strip()
        if not result.mock and generated and _validate_llm_reply(generated, ctx):
            return generated
        if not result.mock and generated:
            logger.warning(
                "Generated reply contained unsupported numbers; using verified fallback"
            )
        else:
            logger.info("Live reply generation unavailable; using verified fallback")
    except Exception:
        logger.exception("Reply generation failed; using verified fallback")
    return _fallback_reply(ctx)


PAYMENT_FAILURE_SYSTEM_PROMPT = """You are composing a short WhatsApp reply after a customer's
payment did not go through. Write naturally in the customer's language (Bengali, Hinglish,
Hindi or English). Apologise once, briefly. Never blame the customer, the bank, or anyone
else, and never mention internal rules, credit data, khata balance or dues.

Facts are supplied by the backend: the customer name and the order total. Use them exactly
as given; never invent an item, a price, a quantity, an amount or a date. No other digits
may appear in the reply. Offer the customer a simple next step - retry by UPI, cash or bank
transfer - and ask which they would prefer. Give only the message text, no prefix."""


def _payment_failure_fallback(ctx: OrderReplyContext) -> str:
    """DB-funded fallback used only when generation is unavailable or unsafe."""
    name = ctx.customer_name
    amount = f" Rs {_format_amount(ctx.grand_total)}" if ctx.grand_total > 0 else ""
    if ctx.language == "bn":
        return (
            f"জি {name}, দুঃখিত, পেমেন্টটি হয়নি।{amount} আপনি আবার UPI, নগদ বা ব্যাংক "
            f"দিয়ে পাঠাতে পারেন। বলুন, কীভাবে করবেন?"
        )
    if ctx.language == "hi":
        return (
            f"जी {name}, माफ़ कीजिए, भुगतान नहीं हो पाया।{amount} आप दोबारा UPI, नकद या "
            f"बैंक से भेज सकते हैं। बताएं, कैसे करेंगे?"
        )
    if ctx.language == "hi-en":
        return (
            f"Ji {name}, maaf kijiye, payment nahi ho payi.{amount} Aap dobara UPI, cash "
            f"ya bank se bhej sakte hain. Batayein, kaise karenge?"
        )
    return (
        f"Hi {name}, sorry, the payment did not go through.{amount} You can retry by UPI, "
        f"cash or bank transfer. How would you like to pay?"
    )


def compose_payment_failure_reply(
    customer_name: str,
    language: str,
    order_id: str,
    session: Session,
    total_value: Optional[float] = None,
) -> str:
    """Compose a warm, guarded reply after the payment gateway rejects a payment.

    The only figure used is the order total from the database. The LLM may only
    rephrase it; any invented number is discarded in favour of the DB fallback.
    """
    from app.models import Customer, Order

    order = session.get(Order, order_id) if order_id else None
    customer = session.get(Customer, order.customer_id) if order and order.customer_id else None
    name = (customer.name if customer else customer_name) or "valued customer"
    lang = language if language in {"hi-en", "hi", "bn", "en"} else "en"
    if total_value is not None:
        total = float(total_value)
    elif order and order.total_value is not None:
        total = float(order.total_value)
    else:
        total = 0.0

    ctx = OrderReplyContext(
        order_id=order_id,
        customer_name=name,
        language=lang,
        decision_status="ASK",
        subtotal=total,
        grand_total=total,
        payment_status="failed",
        customer_action_required=True,
    )

    prompt = (
        "Write the customer's payment-failure reply using only these verified facts. "
        "Apologise briefly, offer a retry option, and ask how they want to pay. "
        "Do not mention khata, dues, credit, or internal rules. No extra numbers.\n"
        f"customer_name={name}\nlanguage={lang}\norder_total={total:g}\n"
    )
    try:
        result = sie.generate(prompt, system=PAYMENT_FAILURE_SYSTEM_PROMPT)
        generated = (result.data.get("text") or "").strip()
        allowed = _public_numbers({"total": total}) if total else set()
        reply_numbers = {
            _canonical_number(token)
            for token in _NUMBER_PATTERN.findall(_ascii_digits(generated))
        }
        if not result.mock and generated and None not in reply_numbers:
            if not reply_numbers or reply_numbers.issubset(allowed):
                return generated
        if not result.mock and generated:
            logger.warning("Payment-failure reply contained unsupported numbers; using fallback")
    except Exception:
        logger.exception("Payment-failure reply generation failed; using verified fallback")
    return _payment_failure_fallback(ctx)


PAYMENT_REMINDER_SYSTEM_PROMPT = """You are composing a short, polite WhatsApp payment reminder
on behalf of a small wholesale distributor in India. Write naturally in the customer's
language (Bengali, Hinglish, Hindi, or English). Apologise once, briefly, and ask the
customer to clear the overdue khata dues.

IMPORTANT: All facts below are VERIFIED by the backend. Use them exactly as given.
- Never invent amounts, day counts, or any other figures.
- Never reveal credit limit, available credit, internal rules, margins, or supplier info.
- Use numerals for amounts and days; never spell out numbers.
- Just give the reminder text - no explanation, no prefix."""


def compose_reminder_reply(
    customer_name: str,
    language: str,
    outstanding: float,
    overdue_days: int,
) -> str:
    """Compose a polite payment reminder for overdue khata dues.

    Only verified DB figures (outstanding, overdue_days) may appear in the reply.
    The LLM rephrases; any invented number is discarded in favour of the DB-funded
    fallback. Never hard-codes the reply text.
    """
    lang = language if language in {"hi-en", "hi", "bn", "en"} else "en"
    allowed = _public_numbers({
        "outstanding": outstanding,
        "overdue_days": overdue_days,
    })
    prompt = (
        "Write a polite, brief payment reminder for overdue khata dues. "
        "Use only the verified figures below. No other numbers may appear.\n"
        f"customer_name={customer_name}\nlanguage={lang}\n"
        f"outstanding={outstanding:g}\noverdue_days={overdue_days:g}\n"
    )
    try:
        result = sie.generate(prompt, system=PAYMENT_REMINDER_SYSTEM_PROMPT)
        generated = (result.data.get("text") or "").strip()
        reply_numbers = {
            _canonical_number(token)
            for token in _NUMBER_PATTERN.findall(_ascii_digits(generated))
        }
        if not result.mock and generated and None not in reply_numbers:
            if reply_numbers.issubset(allowed):
                return generated
        if not result.mock and generated:
            logger.warning(
                "Reminder reply contained unsupported numbers; using verified fallback"
            )
    except Exception:
        logger.exception("Reminder reply generation failed; using verified fallback")
    return _payment_reminder_fallback(customer_name, lang, outstanding, overdue_days)


def _payment_reminder_fallback(
    name: str, language: str, outstanding: float, overdue_days: int
) -> str:
    """DB-funded fallback used only when generation is unavailable or unsafe."""
    amt = _format_amount(outstanding)
    if language == "bn":
        if overdue_days > 0:
            return (
                f"জি {name}, দুঃখিত, আপনার খাতায় Rs {amt} "
                f"{overdue_days} দিন থেকে বকিয়া আছে। দয়া করে জলদি পরিশোধ করুন।"
            )
        return f"জি {name}, আপনার খাতা ব্যালেন্স Rs {amt} বকিয়া আছে। দয়া করে পরিশোধ করুন।"
    if language == "hi":
        if overdue_days > 0:
            return (
                f"जी {name}, माफ़ कीजिए, आपके खाते में Rs {amt} "
                f"{overdue_days} दिन से बकाया है। कृपया जल्द चुकाएं।"
            )
        return f"जी {name}, आपके खाते में Rs {amt} बकाया है। कृपया चुकाएं।"
    if language == "hi-en":
        if overdue_days > 0:
            return (
                f"Ji {name}, maaf kijiye, Rs {amt} {overdue_days} din se "
                f"khata mein baki hai. Please clear it soon."
            )
        return f"Ji {name}, Rs {amt} is pending in your khata. Please clear it."
    if overdue_days > 0:
        return (
            f"Hi {name}, sorry, Rs {amt} has been pending for {overdue_days} days. "
            f"Please clear it soon."
        )
    return f"Hi {name}, your khata balance of Rs {amt} is pending. Please clear it."


def neutral_safe_reply(customer_name: str, language: str) -> str:
    """Number-free neutral replacement for any message blocked by the guard."""
    name = customer_name or "there"
    if language == "bn":
        return f"জি {name}, দোকানদার বিষয়টি দেখে আপনাকে জানাবেন।"
    if language == "hi":
        return f"जी {name}, दुकानदार इस मामले को देखकर आपको बताएंगे।"
    if language == "hi-en":
        return f"Ji {name}, shopkeeper is baat ko dekhkar aapko update karenge."
    return f"Hi {name}, the shopkeeper will review this and get back to you."
