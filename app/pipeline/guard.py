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

_INTERNAL_DISCLOSURES = re.compile(
    r"\bcredit\s+limit\b|\bavailable\s+credit\b|\bcredit\s+balance\b|"
    r"\bkhata\s+balance\b|\boutstanding\b|\byou\s+owe\b|\byour\s+balance\b|"
    r"\boverdue\s+(?:by|amount|balance)\b|\binternal\s+(?:rule|policy|prompt)\b|"
    r"\bprofit\s+margin\b",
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
    normalized_text = re.sub(r"[_\W]+", " ", outgoing_text.casefold())
    policy_disclosure = bool(_INTERNAL_DISCLOSURES.search(normalized_text))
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
