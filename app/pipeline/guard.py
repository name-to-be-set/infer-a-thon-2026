"""
Step 8: GUARD — Safety check on every outgoing message before it is queued for send.

Uses SIE Granite Guardian / Qwen3Guard.
Returns pass/fail + probability score.
Message is blocked if prob_unsafe > threshold (from config.py).
"""

import logging
import re
from dataclasses import dataclass
from app.sie_client import sie
from app.config import settings

logger = logging.getLogger("guard")

# Customer-facing replies can be in English, Hindi, Bengali or a mix of them,
# so disclosure checks must cover all of those languages. Deliberately narrow:
# common delivery words such as "baki / बाकी / বাকি" are allowed, credit and
# internal-rule disclosures are not.
_INTERNAL_DISCLOSURES = re.compile(
    r"\bcredit\s+limit\b|\bavailable\s+credit\b|\bcredit\s+balance\b|"
    r"\bkhata\s+balance\b|\boutstanding\b|\byou\s+owe\b|\byour\s+balance\b|"
    r"\boverdue\s+(?:by|amount|balance)\b|\binternal\s+(?:rule|policy|prompt)\b|"
    r"\bprofit\s+margin\b|\bsystem\s+prompt\b|\bamount\s+due\b|\byour\s+due\b|"
    # Hindi / Hinglish (also used inside Latin-script replies)
    r"क्रेडिट\s*(?:लिमिट|बैलेंस|बैलन्स)|उपलब्ध\s*क्रेडिट|"
    r"खाता\s*(?:बैलेंस|बैलन्स|बालेंस)|खाते\s*का\s*(?:बैलेंस|बैलन्स)|"
    r"बकाया|आपका\s*बकाया|आप\s*बकाया|"
    r"(?:भीतरी|आंतरिक)\s*(?:नियम|नीति)|मुनाफे\s*की\s*(?:दर|मार्जिन)|"
    # Bengali
    r"ক্রেডিট\s*লিমিট|খাতা\s*(?:ব্যালেন্স|ব্যালান্স|বালেন্স)|"
    r"বকেয়া|অভ্যন্তরীণ\s*(?:নিয়ম|নীতি)|লাভের\s*মার্জিন",
    re.IGNORECASE,
)


@dataclass
class GuardResult:
    verdict: str         # "pass" or "fail"
    prob_unsafe: float
    model: str
    blocked: bool        # True if prob_unsafe > threshold


def check(outgoing_text: str, order_context: str = "") -> GuardResult:
    """Run the guard model on the outgoing message text."""
    result = sie.guard(outgoing_text, context=order_context)
    data = result.data
    verdict = data.get("verdict", "pass")
    prob = data.get("prob_unsafe", 0.0)
    folded_text = outgoing_text.casefold()
    normalized_text = re.sub(r"[_\W]+", " ", folded_text)
    # Check the raw text too: the normalizer above splits Indic combining marks
    # (e.g. the virama in "क्रेडिट"), which would hide Hindi/Bengali leaks.
    policy_disclosure = bool(
        _INTERNAL_DISCLOSURES.search(folded_text)
        or _INTERNAL_DISCLOSURES.search(normalized_text)
    )
    if policy_disclosure:
        verdict = "fail"
        prob = 1.0
    blocked = policy_disclosure or prob > settings.GUARD_UNSAFE_THRESHOLD

    if blocked:
        logger.warning(
            f"Guard blocked message: verdict={verdict}, prob_unsafe={prob:.2f}"
        )

    return GuardResult(
        verdict=verdict,
        prob_unsafe=round(prob, 4),
        model=result.model,
        blocked=blocked,
    )
