"""
Step 3: UNDERSTAND — Detect language and intent from the plain text.

Intent classes:
  order           → buyer wants to place or add to an order
  change          → modify an existing order (cancel item, change qty)
  payment         → confirming a payment / asking about dues
  query           → checking stock, price, delivery status
  other           → noise, greeting, unrelated
"""

import re
import logging
from dataclasses import dataclass
from app.sie_client import sie

logger = logging.getLogger("understand")

INTENT_KEYWORDS = {
    "order": [
        "bhej", "chahiye", "dena", "order", "mangwana", "box", "packet",
        "want", "send", "need", "deliver",
    ],
    "change": [
        "cancel", "badal", "change", "remove", "update", "less", "more", "edit",
    ],
    "payment": [
        "paid", "paisa", "payment", "upi", "bank", "transfer", "receipt",
        "kitna", "baaki", "pending",
    ],
    "query": [
        "stock", "kitna hai", "price", "rate", "kab", "when", "available",
        "status", "kahan",
    ],
}

LANG_PATTERNS = {
    "hi": re.compile(r"[\u0900-\u097F]"),          # Devanagari script
    "hi-en": re.compile(r"\b(hai|ka|ki|ke|se|ko|ne|bhi|aur|ya|agar|aaj|kal)\b", re.I),
    "en": re.compile(r"\b(the|is|are|was|were|have|has|will|would)\b", re.I),
}


@dataclass
class UnderstandResult:
    language: str
    intent: str
    confidence: float


def detect_language(text: str) -> str:
    if LANG_PATTERNS["hi"].search(text):
        return "hi"
    if LANG_PATTERNS["hi-en"].search(text):
        return "hi-en"
    return "en"


def detect_intent(text: str) -> str:
    text_lower = text.lower()
    scores = {intent: 0 for intent in INTENT_KEYWORDS}
    for intent, kws in INTENT_KEYWORDS.items():
        for kw in kws:
            if kw in text_lower:
                scores[intent] += 1
    # Pick highest; fallback to "order" for ambiguous short messages
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return "other"
    return best


def understand(text: str) -> UnderstandResult:
    language = detect_language(text)
    intent = detect_intent(text)
    return UnderstandResult(language=language, intent=intent, confidence=0.85)
