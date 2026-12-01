"""
Step 8: GUARD — Safety check on every outgoing message before it is queued for send.

Uses SIE Granite Guardian / Qwen3Guard.
Returns pass/fail + probability score.
Message is blocked if prob_unsafe > threshold (from config.py).
"""

import logging
from dataclasses import dataclass
from app.sie_client import sie
from app.config import settings

logger = logging.getLogger("guard")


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
    blocked = prob > settings.GUARD_UNSAFE_THRESHOLD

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
