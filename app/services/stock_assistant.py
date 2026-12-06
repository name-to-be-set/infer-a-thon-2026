"""Text, voice, and image-assisted stock reports for the WhatsApp simulator."""

import re
from typing import Optional

from sqlmodel import Session, select

from app.models import Catalogue
from app.pipeline.match import match_item
from app.services import audit as audit_svc, stock as stock_svc
from app.sie_client import CallResult, SIEGateway, sie


CONFIDENCE_THRESHOLD = 0.85

_RESTOCK_MARKERS = (
    "received", "restock", "restocked", "delivery came", "delivered",
    "arrived", "new stock", "stock came", "aaya", "aaye", "aayi",
)
_LOSS_MARKERS = {
    "damaged": ("damaged", "damage", "broken", "destroyed", "toota", "tooti"),
    "spoiled": ("rotten", "spoiled", "spoilt", "sada", "sadi", "kharab", "kharaab"),
    "expired": ("expired", "expiry", "expire"),
    "other": ("waste", "discard", "unsellable"),
}


def _catalogue_items(session: Session) -> list[Catalogue]:
    return session.exec(
        select(Catalogue).where(Catalogue.is_active == True)  # noqa: E712
    ).all()


def _contains_term(text: str, term: str) -> bool:
    return bool(
        re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, flags=re.I)
    )


def _offline_parse(text: str, items: list[Catalogue]) -> dict:
    """Conservative text-only parsing used when SIE is not configured."""
    lowered = text.casefold()
    if re.search(r"\b(?:no|not|never|didn't|did not|nahi|nahin)\b", lowered):
        raise ValueError(
            "The report contains a negated or unclear statement; no stock was changed."
        )

    matched = {}
    matched_terms = []
    for product in items:
        terms = [product.sku, product.name] + product.get_aliases()
        for term in terms:
            if term and _contains_term(text, term):
                matched[product.sku] = product
                matched_terms.append(term)
                break

    if len(matched) != 1:
        raise ValueError(
            "Name one catalogue product or SKU clearly; no stock was changed."
        )

    restock = any(marker in lowered for marker in _RESTOCK_MARKERS)
    loss_reasons = [
        reason
        for reason, markers in _LOSS_MARKERS.items()
        if any(marker in lowered for marker in markers)
    ]
    if restock == bool(loss_reasons) or len(loss_reasons) > 1:
        raise ValueError(
            "Say whether stock was received or is damaged/spoiled/expired; "
            "no stock was changed."
        )

    quantity_text = text
    for term in matched_terms:
        quantity_text = re.sub(re.escape(term), " ", quantity_text, flags=re.I)
    numbers = re.findall(r"(?<!\w)\d+(?!\w)", quantity_text)
    if len(numbers) != 1 or int(numbers[0]) < 1:
        raise ValueError(
            "Give one positive whole-number quantity; no stock was changed."
        )

    return {
        "product_query": next(iter(matched.values())).name,
        "quantity": int(numbers[0]),
        "action": "restock" if restock else "remove",
        "reason": "received" if restock else loss_reasons[0],
        "supplier": "",
        "confidence": 1.0,
    }


def _match_product(
    session: Session,
    product_query: str,
    items: list[Catalogue],
    gateway: SIEGateway,
) -> Catalogue:
    query = product_query.strip().casefold()
    for product in items:
        terms = [product.sku, product.name] + product.get_aliases()
        if any(term and term.casefold() == query for term in terms):
            return product

    if gateway.live:
        result = match_item(session, product_query)
        if (
            result.status == "matched"
            and result.best is not None
            and "(mock)" not in result.model_used
        ):
            matched = next(
                (product for product in items if product.sku == result.best.sku),
                None,
            )
            if matched is not None:
                return matched

    raise ValueError(
        "I could not confidently identify that catalogue item. Use its exact "
        "name or SKU; no stock was changed."
    )


def _validate_report(data: dict) -> dict:
    query = data.get("product_query")
    quantity = data.get("quantity")
    action = data.get("action")
    reason = data.get("reason")
    confidence = data.get("confidence")
    supplier = data.get("supplier", "")

    if not isinstance(query, str) or not query.strip():
        raise ValueError(
            "The product could not be identified clearly; no stock was changed."
        )
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise ValueError(
            "The quantity must be one positive whole number; no stock was changed."
        )
    if action not in ("restock", "remove"):
        raise ValueError("The stock action is unclear; no stock was changed.")
    if action == "restock" and reason != "received":
        raise ValueError(
            "The report does not clearly describe received stock; no stock was changed."
        )
    if action == "remove" and reason not in ("damaged", "spoiled", "expired", "other"):
        raise ValueError(
            "The reason for removing stock is unclear; no stock was changed."
        )
    if (
        isinstance(confidence, bool)
        or not isinstance(confidence, (int, float))
        or confidence < CONFIDENCE_THRESHOLD
    ):
        raise ValueError(
            "The report is ambiguous. Add a clear product, action, and quantity; "
            "no stock was changed."
        )
    if not isinstance(supplier, str):
        supplier = ""
    return {
        "product_query": query.strip(),
        "quantity": quantity,
        "action": action,
        "reason": reason,
        "supplier": supplier.strip() or None,
    }


def _result_text(result: CallResult, key: str) -> str:
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        return ""
    value = data.get(key)
    return value.strip() if isinstance(value, str) else ""


def _plural_unit(unit: str, quantity: int) -> str:
    if quantity == 1 or unit.casefold() in ("pcs", "kg", "g", "l", "ml"):
        return unit
    if unit.casefold().endswith(("s", "x", "z", "ch", "sh")):
        return unit + "es"
    return unit + "s"


def process_stock_report(
    session: Session,
    *,
    text: str = "",
    audio: Optional[bytes] = None,
    audio_format: Optional[str] = None,
    image: Optional[bytes] = None,
    gateway: Optional[SIEGateway] = None,
) -> dict:
    """Interpret one report, then apply its validated stock change."""
    gateway = gateway or sie
    if len(text) > 2000:
        raise ValueError("Report text is too long; no stock was changed.")
    if (audio is not None or image is not None) and not gateway.live:
        raise RuntimeError(
            "Voice and image reports need a configured SIE_API_KEY. "
            "No stock was changed."
        )

    transcript = ""
    image_text = ""
    model_names = []
    if audio is not None:
        if audio_format not in ("wav", "mp3", "ogg", "m4a", "flac", "webm"):
            raise ValueError("Unsupported audio format; no stock was changed.")
        if not audio:
            raise ValueError("The audio file is empty; no stock was changed.")
        transcription = gateway.transcribe_audio_bytes(audio, audio_format)
        transcript = _result_text(transcription, "transcript")
        if not transcript:
            raise RuntimeError("SIE could not transcribe the audio; no stock was changed.")
        model_names.append(transcription.model)
    if image is not None:
        if not image:
            raise ValueError("The image file is empty; no stock was changed.")
        ocr = gateway.ocr_image_bytes(image)
        image_text = _result_text(ocr, "text")
        if not image_text:
            raise RuntimeError("SIE could not read the image; no stock was changed.")
        model_names.append(ocr.model)

    report_text = "\n".join(
        part.strip() for part in (text, transcript, image_text) if part.strip()
    )
    if not report_text:
        raise ValueError(
            "Add a text, voice, or image report before submitting; no stock was changed."
        )

    items = _catalogue_items(session)
    if gateway.live:
        extraction = gateway.extract_stock_report(report_text)
        parsed = _validate_report(extraction.data)
        model_names.append(extraction.model)
    else:
        parsed = _validate_report(_offline_parse(report_text, items))

    product = _match_product(session, parsed["product_query"], items, gateway)
    if parsed["action"] == "remove" and parsed["quantity"] > product.stock:
        raise ValueError(
            f"Only {product.stock} {product.unit} of {product.name} are in stock. "
            "The report quantity exceeds that; no stock was changed."
        )

    if parsed["action"] == "restock":
        stock_info, fillable = stock_svc.restock(
            session,
            product.sku,
            parsed["quantity"],
            supplier=parsed["supplier"],
            notes=f"WhatsApp simulator report: {report_text[:180]}",
            created_by="whatsapp_simulator",
        )
    else:
        stock_info = stock_svc.adjust(
            session,
            product.sku,
            -parsed["quantity"],
            reason=f"{parsed['reason']}: {report_text[:180]}",
            created_by="whatsapp_simulator",
        )
        fillable = []

    model_used = ", ".join(dict.fromkeys(model_names)) or "text rules"
    audit_svc.log(
        session,
        "stock_assistant",
        actor="owner",
        input_summary=(
            f"sku={product.sku} action={parsed['action']} "
            f"quantity={parsed['quantity']}"
        ),
        output_summary=f"stock={stock_info['stock']} source={model_used}",
        model_used=model_used,
    )

    return {
        "status": "applied",
        "action": parsed["action"],
        "reason": parsed["reason"],
        "quantity": parsed["quantity"],
        "stock": stock_info,
        "fillable_orders": fillable,
        "transcript": transcript,
        "image_text": image_text,
        "model_used": model_used,
        "message": (
            f"{parsed['quantity']} {_plural_unit(product.unit, parsed['quantity'])} "
            f"of {product.name} "
            f"{'added' if parsed['action'] == 'restock' else 'removed'}; "
            f"new stock is {stock_info['stock']}."
        ),
    }
