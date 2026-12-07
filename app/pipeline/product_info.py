"""Answer product price and stock questions from the live catalogue."""

import re
from dataclasses import dataclass
from typing import Optional

from sqlmodel import Session, select

from app.models import Catalogue
from app.services.stock import get_stock_status


_PRICE_TERMS = re.compile(
    r"\b(?:price|cost|rate|daam|dam|bhav)\b|कीमत|दाम|मूल्य|দাম|দর",
    re.IGNORECASE,
)
_STOCK_TERMS = re.compile(
    r"\b(?:stock|available|availability|in stock|have)\b|"
    r"মজুত|স্টক|আছে|उपलब्ध|मिलेगा|मिलेगी",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProductAnswer:
    text: str
    needs_clarification: bool = False


def _normalise(value: str) -> str:
    return " ".join(re.findall(r"[\w]+", value.casefold()))


def answer_product_question(
    session: Session,
    text: str,
    language: str = "en",
) -> Optional[ProductAnswer]:
    """Return a catalogue-backed answer, or None when this is not a product query."""
    asks_price = bool(_PRICE_TERMS.search(text))
    asks_stock = bool(_STOCK_TERMS.search(text))
    if not asks_price and not asks_stock:
        return None

    query = _normalise(text)
    candidates = []
    for product in session.exec(
        select(Catalogue).where(Catalogue.is_active == True)  # noqa: E712
    ).all():
        labels = [product.name] + product.get_aliases()
        normalised_labels = [_normalise(label) for label in labels]
        matched_lengths = [
            len(label)
            for label in normalised_labels
            if label and label in query
        ]
        if matched_lengths:
            candidates.append((max(matched_lengths), product))

    if not candidates:
        if language == "hi":
            return ProductAnswer("कौन-सा उत्पाद और पैक चाहिए?", True)
        if language == "bn":
            return ProductAnswer("কোন পণ্য এবং কোন প্যাকটি জানতে চাইছেন?", True)
        return ProductAnswer("Which product and pack size do you mean?", True)

    longest_match = max(length for length, _ in candidates)
    products = {
        product.sku: product
        for length, product in candidates
        if length == longest_match
    }
    if len(products) != 1:
        if language == "hi":
            return ProductAnswer("कृपया उत्पाद का नाम और पैक का आकार बताएं।", True)
        if language == "bn":
            return ProductAnswer("পণ্যের নাম এবং প্যাকের মাপটি বলবেন?", True)
        return ProductAnswer("Which product and pack size should I check?", True)

    product = next(iter(products.values()))
    details = []
    if asks_price:
        if language == "hi":
            details.append(f"कीमत Rs {product.price:g} प्रति {product.unit}")
        elif language == "bn":
            details.append(f"দাম Rs {product.price:g} প্রতি {product.unit}")
        else:
            details.append(f"Rs {product.price:g} per {product.unit}")
    if asks_stock:
        status = next(
            item for item in get_stock_status(session)
            if item["sku"] == product.sku
        )
        stock = status["available"]
        unit = product.unit if stock == 1 else {
            "bag": "bags",
            "box": "boxes",
            "pack": "packs",
            "unit": "units",
        }.get(product.unit, product.unit)
        if language == "hi":
            details.append(f"{stock:g} {unit} उपलब्ध")
        elif language == "bn":
            details.append(f"{stock:g} {unit} পাওয়া যাচ্ছে")
        else:
            details.append(f"{stock:g} {unit} currently available")
    return ProductAnswer(f"{product.name}: {', '.join(details)}.")
