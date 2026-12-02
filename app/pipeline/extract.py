"""
Step 4: EXTRACT — Pull structured fields out of plain text.

Uses SIE GLiNER for entity tagging first, then a small LLM to format into
clean JSON that matches our Pydantic Order schema.

Output is a list of raw items (item text, qty, unit) plus buyer name.
Downstream steps (match, decide) fill in the rest.
"""

import re
import json
import logging
from dataclasses import dataclass, field
from typing import List, Optional

from app.sie_client import sie

logger = logging.getLogger("extract")

# Devanagari digit map
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Unit normalisation table
UNIT_MAP = {
    "dozen": 12, "doz": 12,
    "half carton": 0.5, "1/2 carton": 0.5,
    "half box": 0.5, "1/2 box": 0.5,
    "carton": 1, "box": 1, "packet": 1, "pack": 1, "pkt": 1, "peti": 1, "basta": 1,
    "kg": 1, "gram": 0.001, "g": 0.001,
    "litre": 1, "ltr": 1, "l": 1, "ml": 0.001,
    "piece": 1, "pcs": 1, "unit": 1, "nos": 1,
    "bag": 1, "sack": 1,
}

# Relative date resolution (simple)
RELATIVE_DATES = {
    "aaj": 0, "today": 0,
    "kal": 1, "tomorrow": 1, "kl": 1,
    "parso": 2, "day after": 2,
}


@dataclass
class RawItem:
    text: str
    qty: float
    unit: str
    raw_date: Optional[str] = None


@dataclass
class ExtractResult:
    buyer_raw: Optional[str]
    items: List[RawItem] = field(default_factory=list)
    requested_date_offset: int = 0   # days from today
    missing_fields: List[str] = field(default_factory=list)
    confidence: float = 0.9


def normalise_units(unit_str: str) -> tuple[str, float]:
    """Return (canonical_unit, multiplier)."""
    unit_lower = unit_str.lower().strip()
    for key, mult in UNIT_MAP.items():
        if key in unit_lower:
            return key, mult
    return unit_str, 1.0


def normalise_number(text: str) -> Optional[float]:
    """Handle Devanagari digits and simple fractions."""
    text = text.translate(DEVANAGARI_DIGITS).strip()
    # Handle fractions like "1/2"
    if "/" in text:
        parts = text.split("/")
        try:
            return float(parts[0]) / float(parts[1])
        except (ValueError, ZeroDivisionError):
            return None
    try:
        return float(text)
    except ValueError:
        return None


def _fallback_parse(text: str) -> ExtractResult:
    """
    Heuristic parser used when SIE extract is unavailable.
    Handles patterns like: "item qty unit, item qty unit"
    """
    items = []
    buyer = None
    date_offset = 1  # default "kal"

    # Detect relative date
    for phrase, offset in RELATIVE_DATES.items():
        if phrase in text.lower():
            date_offset = offset
            break

    # Try to find buyer from common patterns: "bhaiya", "ji" proximity
    bhai_match = re.search(r'(\w+\s*(ji|bhai))', text, re.I)
    if bhai_match:
        buyer = bhai_match.group(0)

    # Pattern: word(s) + number + unit
    pattern = re.compile(
        r'([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F\s\-]+?)\s+'
        r'([0-9०-९/]+(?:\.[0-9]+)?)\s*'
        r'(kg|g|ml|ltr|l|box|packet|pack|pkt|pcs|unit|nos|bag|dozen|carton|pc)?',
        re.I
    )
    for m in pattern.finditer(text):
        item_text = m.group(1).strip()
        qty_str = m.group(2).strip()
        unit_str = m.group(3) or "unit"
        qty = normalise_number(qty_str)
        if qty and len(item_text) > 2 and item_text.lower() not in RELATIVE_DATES:
            unit, _ = normalise_units(unit_str)
            items.append(RawItem(text=item_text, qty=qty, unit=unit))

    missing = []
    if not buyer:
        missing.append("buyer")
    if not items:
        missing.append("items")

    return ExtractResult(
        buyer_raw=buyer,
        items=items,
        requested_date_offset=date_offset,
        missing_fields=missing,
        confidence=0.75,
    )


def extract(text: str) -> ExtractResult:
    """Main extract call: SIE GLiNER entities → clean structure."""
    # Detect date offset first
    date_offset = 1
    for phrase, offset in RELATIVE_DATES.items():
        if phrase in text.lower():
            date_offset = offset
            break

    try:
        result = sie.extract_entities(
            text,
            labels=["buyer", "item", "quantity", "unit", "date", "price"]
        )
        entities = result.data.get("entities", {})
        confidence = result.data.get("confidence", 0.85)

        buyer = entities.get("buyer", [None])[0]
        raw_items = entities.get("item", [])
        quantities = entities.get("quantity", [])
        units = entities.get("unit", [])

        items = []
        for i, item_text in enumerate(raw_items):
            qty_str = quantities[i] if i < len(quantities) else "1"
            unit_str = units[i] if i < len(units) else "unit"
            qty = normalise_number(qty_str) or 1.0
            unit, _ = normalise_units(unit_str)
            items.append(RawItem(text=item_text, qty=qty, unit=unit))

        missing = []
        if not buyer:
            missing.append("buyer")
        if not items:
            missing.append("items")

        # GLiNER found nothing usable -> heuristic parser as second chance
        if not items and not entities.get("item"):
            logger.info("GLiNER returned no items; using heuristic parser")
            return _fallback_parse(text)

        return ExtractResult(
            buyer_raw=buyer,
            items=items,
            requested_date_offset=date_offset,
            missing_fields=missing,
            confidence=confidence,
        )

    except Exception as e:
        logger.warning(f"SIE extract failed, using heuristic fallback: {e}")
        return _fallback_parse(text)
