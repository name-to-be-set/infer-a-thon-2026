"""
Step 3: UNDERSTAND — Detect language and intent from the plain text.

Intent classes:
  order           → buyer wants to place or add to an order
  change          → modify an existing order (cancel item, change qty)
  question        → checking stock, price, dues, or delivery status
  greeting        → greeting or thanks without an order
"""

import re
import logging
from dataclasses import dataclass
from app.sie_client import sie

logger = logging.getLogger("understand")

INTENT_KEYWORDS = {
    "order": [
        "bhej", "bhejo", "bhejdo", "chahiye", "chahie", "dena", "dedo", "kar do",
        "order", "mangwana", "mangwa", "box", "packet", "peti", "basta", "carton",
        "want", "send", "need", "deliver", "booking", "jaldi", "poora",
        "pathan", "পাঠান", "দিন", "লাগবে", "দিবেন",
    ],
    "change": [
        "cancel", "badal", "change", "remove", "update", "less", "more", "edit",
    ],
    "question": [
        "paid", "paisa", "payment", "upi", "bank", "transfer", "receipt",
        "baaki", "pending", "stock", "price", "rate", "kab", "when",
        "available", "status", "kahan", "kitna", "koto", "kya hai",
        "দাম", "দর", "কবে", "কত",
    ],
    "greeting": [
        "hello", "hi", "hey", "namaste", "namaskar", "good morning",
        "good evening", "salaam", "ধন্যবাদ",
    ],
}

DEVANAGARI = re.compile(r"[\u0900-\u097f]")
BENGALI = re.compile(r"[\u0980-\u09ff]")
HINDI_LATIN_WORDS = {
    "aaj", "aur", "bhej", "bhejo", "bhejdo", "bhaiya", "chahiye",
    "chahie", "dena", "dedo", "do", "hai", "kal", "ka", "ke", "ki",
    "ko", "kripya", "mangwa", "mangwana", "mein", "nahi", "paanch",
    "parso", "paisa", "se", "teen", "wala", "wali",
}
ENGLISH_WORDS = {
    "a", "are", "available", "box", "boxes", "can", "delivery", "for",
    "how", "is", "need", "of", "please", "price", "send", "stock",
    "the", "tomorrow", "want", "what", "when", "will",
}


@dataclass
class UnderstandResult:
    language: str
    intent: str
    confidence: float


def detect_language(text: str) -> str:
    if BENGALI.search(text):
        return "bn"

    words = set(re.findall(r"[a-z]+", text.casefold()))
    if DEVANAGARI.search(text):
        return "hi-en" if words else "hi"
    if words & HINDI_LATIN_WORDS:
        return "hi-en"
    if words & ENGLISH_WORDS:
        return "en"
    return "en"


def detect_intent(text: str) -> str:
    text_lower = text.casefold()
    if any(keyword in text_lower for keyword in INTENT_KEYWORDS["change"]):
        return "change"
    strong_order_terms = {
        "bhej", "bhejo", "bhejdo", "chahiye", "chahie", "dena", "dedo",
        "kar do", "mangwana", "mangwa", "send", "deliver",
        "booking", "pathan", "পাঠান", "দিন", "লাগবে", "দিবেন",
    }
    if any(keyword in text_lower for keyword in strong_order_terms):
        return "order"
    if (
        re.search(r"\b(?:khata|baki|baaki|credit)\b|खाता|बाकी|খাতা|বাকি", text_lower)
        and re.search(r"\b(?:aaj|today|abhi|आज|আজ)\b", text_lower)
        and re.search(r"[0-9०-९০-৯]", text_lower)
    ):
        return "question"
    if (
        any(keyword in text_lower for keyword in INTENT_KEYWORDS["question"])
        or "?" in text
    ):
        return "question"
    if re.search(
        r"[0-9०-९০-৯]|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|"
        r"ek|do|teen|tin|char|chaar|panch|paanch|saat|aath|nau|das)\b",
        text_lower,
    ):
        return "order"
    if any(
        re.search(rf"(?<!\w){re.escape(keyword)}(?!\w)", text_lower)
        for keyword in INTENT_KEYWORDS["greeting"]
    ):
        return "greeting"
    if any(keyword in text_lower for keyword in INTENT_KEYWORDS["order"]):
        return "order"
    return "question"


def understand(text: str) -> UnderstandResult:
    language = detect_language(text)
    intent = detect_intent(text)
    return UnderstandResult(language=language, intent=intent, confidence=0.85)
