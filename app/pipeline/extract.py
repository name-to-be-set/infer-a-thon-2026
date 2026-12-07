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

# Hindi and Bengali digit maps
DEVANAGARI_DIGITS = str.maketrans(
    "०१२३४५६७८९০১২৩৪৫৬৭৮৯",
    "01234567890123456789",
)

# Unit normalisation table
UNIT_MAP = {
    "dozen": 12, "doz": 12, "darjan": 12,
    "half carton": 0.5, "1/2 carton": 0.5,
    "half box": 0.5, "1/2 box": 0.5,
    "carton": 1, "case": 1, "box": 1, "packet": 1, "pack": 1,
    "pkt": 1, "peti": 1, "basta": 1, "kg": 1, "kgs": 1,
    "gram": 0.001, "grams": 0.001, "g": 0.001,
    "litre": 1, "litres": 1, "ltr": 1, "l": 1, "ml": 0.001,
    "piece": 1, "pieces": 1, "pc": 1, "pcs": 1, "unit": 1, "nos": 1,
    "bag": 1, "bags": 1, "sack": 1, "sacks": 1,
}

# Relative date resolution (simple)
RELATIVE_DATES = {
    "aaj": 0, "today": 0,
    "kal": 1, "tomorrow": 1, "kl": 1,
    "parso": 2, "day after": 2, "পরশু": 2, "আগামীকাল": 1,
}

NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "ek": 1, "eka": 1, "এক": 1,
    "two": 2, "do": 2, "dui": 2, "দুই": 2,
    "three": 3, "teen": 3, "tin": 3, "তিন": 3,
    "four": 4, "char": 4, "chaar": 4, "চার": 4,
    "five": 5, "panch": 5, "paanch": 5, "পাঁচ": 5,
    "six": 6, "chhe": 6, "ছয়": 6,
    "seven": 7, "saat": 7, "সাত": 7,
    "eight": 8, "aath": 8, "আট": 8,
    "nine": 9, "nau": 9, "নয়": 9,
    "ten": 10, "das": 10, "দশ": 10,
}

_NUMBER_PATTERN = "|".join(
    re.escape(word) for word in sorted(NUMBER_WORDS, key=len, reverse=True)
)
_UNIT_PATTERN = (
    r"cartons?|cases?|box(?:es)?|packets?|packs?|pkts?|peti|basta|bags?|sacks?|"
    r"dozen|doz|darjan|kg|kgs|grams?|g|litres?|ltr|ml|l|pcs?|units?|nos"
)
_QUANTITY_PATTERN = re.compile(
    rf"(?P<number>\d+(?:\.\d+)?|(?<!\w)(?:{_NUMBER_PATTERN})(?!\w))"
    rf"(?:\s*(?P<dozen>dozen|doz|darjan))?"
    rf"(?:\s*(?P<unit>{_UNIT_PATTERN}))?",
    re.IGNORECASE,
)
_WEIGHT_UNITS = {"kg", "kgs", "g", "gram", "grams", "ml", "l", "ltr", "litre", "litres"}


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
    aliases = {
        "cartons": "carton", "cases": "case", "boxes": "box",
        "packets": "packet", "packs": "pack", "pkts": "pkt",
        "bags": "bag", "sacks": "sack", "pieces": "piece",
        "pcs": "piece", "pc": "piece", "kgs": "kg",
        "grams": "gram", "g": "gram", "litres": "litre",
        "ltr": "litre", "l": "litre", "nos": "unit",
    }
    unit_lower = aliases.get(unit_lower, unit_lower)
    if unit_lower in UNIT_MAP:
        return unit_lower, UNIT_MAP[unit_lower]
    return unit_str, 1.0


def normalise_number(text: str) -> Optional[float]:
    """Handle Hindi/Bengali digits, number words, dozens, and fractions."""
    text = text.translate(DEVANAGARI_DIGITS).strip()
    dozen_match = re.fullmatch(
        r"([a-z\u0980-\u09ff\u0900-\u097f]+)\s+(?:dozen|doz|darjan)",
        text,
        re.IGNORECASE,
    )
    if dozen_match:
        count = normalise_number(dozen_match.group(1))
        return count * 12 if count is not None else None
    if text.casefold() in NUMBER_WORDS:
        return float(NUMBER_WORDS[text.casefold()])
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
    Heuristic parser for transcripts and mixed-language order messages.
    """
    normalized_text = text.translate(DEVANAGARI_DIGITS)
    date_offset = 1
    for phrase, offset in RELATIVE_DATES.items():
        if phrase in normalized_text.casefold():
            date_offset = offset
            break

    segments = [
        segment.strip()
        for segment in re.split(r"[\n,;]+|\s+(?:and|aur|और|এবং)\s+", normalized_text, flags=re.I)
        if segment.strip()
    ]
    buyer = None
    if segments:
        first_segment = re.sub(r"^(?:buyer|customer|shop)\s*:\s*", "", segments[0], flags=re.I)
        if re.search(r"\b(?:ji|kirana|stores?|mart|bazaar|shop)\b", first_segment, re.I):
            buyer = first_segment.strip(" .:-")
        else:
            buyer_match = re.match(
                r"^\s*(.+?\b(?:ji|kirana|stores?|mart|bazaar|shop)\b)",
                normalized_text,
                re.I,
            )
            if buyer_match:
                buyer = buyer_match.group(1).strip(" .:-")

    items = []
    missing = []
    for segment in segments:
        if buyer and segment.casefold().strip() == buyer.casefold():
            continue
        item_segment = segment
        if buyer:
            item_segment = re.sub(re.escape(buyer), " ", item_segment, count=1, flags=re.I)
        item_segment = re.sub(r"^(?:buyer|customer|shop)\s*:\s*", "", item_segment, flags=re.I)
        if not item_segment.strip():
            continue

        candidates = []
        for candidate in _QUANTITY_PATTERN.finditer(item_segment):
            raw_unit = (candidate.group("unit") or "").casefold()
            if raw_unit in _WEIGHT_UNITS:
                continue
            candidates.append(candidate)

        if not candidates:
            if re.search(r"[A-Za-z\u0900-\u097f\u0980-\u09ff]", item_segment):
                missing.append("quantity")
            continue

        quantity_match = candidates[-1]
        qty = normalise_number(quantity_match.group("number"))
        if qty is None:
            missing.append("quantity")
            continue
        dozen = quantity_match.group("dozen")
        if dozen:
            qty *= 12
            unit = "unit"
        else:
            unit_name, _ = normalise_units(quantity_match.group("unit") or "unit")
            unit = unit_name

        item_text = (
            item_segment[:quantity_match.start()]
            + " "
            + item_segment[quantity_match.end():]
        )
        item_text = re.sub(
            r"\b(?:please|send|deliver|want|need|bhej(?:na|do|o)?|"
            r"dena|dedo|chahiye|chahie|pathan|chao|"
            r"today|tomorrow|aaj|kal|parso|kl|"
            r"ek|one|a|an|of|please)\b|"
            r"পাঠান|দিন|লাগবে|আগামীকাল|পরশু",
            " ",
            item_text,
            flags=re.I,
        )
        item_text = re.sub(r"\s+", " ", item_text).strip(" ,.-:")
        if len(item_text) < 2:
            missing.append("item")
            continue
        items.append(RawItem(text=item_text, qty=qty, unit=unit))

    if not buyer:
        missing.append("buyer")
    if not items:
        missing.append("items")

    return ExtractResult(
        buyer_raw=buyer,
        items=items,
        requested_date_offset=date_offset,
        missing_fields=list(dict.fromkeys(missing)),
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
        if getattr(result, "mock", False):
            return _fallback_parse(text)
        entities = result.data.get("entities", {})
        confidence = result.data.get("confidence", 0.85)

        buyer = entities.get("buyer", [None])[0]
        raw_items = entities.get("item", [])
        quantities = entities.get("quantity", [])
        units = entities.get("unit", [])

        items = []
        missing = []
        for i, item_text in enumerate(raw_items):
            qty_str = quantities[i] if i < len(quantities) else None
            unit_str = units[i] if i < len(units) else "unit"
            qty = normalise_number(qty_str) if qty_str else None
            if qty is None:
                missing.append("quantity")
                continue
            unit, multiplier = normalise_units(unit_str)
            qty *= multiplier
            if multiplier == 12:
                unit = "unit"
            items.append(RawItem(text=item_text, qty=qty, unit=unit))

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
