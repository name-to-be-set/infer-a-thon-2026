"""
Step 5: MATCH — Map raw item text / buyer names / repeat orders to real data.

Superlinked (SIE) is used here as a real, visible part of the agent:
  EMBED  (bge-m3)   -> semantic similarity, handles 'magi' vs 'Maggi'
  RERANK (Qwen3)    -> cross-encoder confidence over the top candidates
Both signals are combined; the model names and confidence are returned so the
pipeline can write them into the audit log. No key => deterministic mock mode.

Thresholds (from config.py):
  score >= 0.80 AND gap to 2nd >= 0.10 → matched
  0.50 <= score < 0.80 OR gap < 0.10   → ask (one question)
  score < 0.50                         → no_match
"""

import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from sqlmodel import Session, select

from app.database import get_session_id
from app.config import settings
from app.models import Catalogue, Customer, Order, OrderItem, OrderStatus
from app.sie_client import cosine_similarity, sie

logger = logging.getLogger("match")


@dataclass
class MatchCandidate:
    sku: str
    name: str
    score: float


@dataclass
class MatchResult:
    status: str                      # matched | ask | no_match
    best: Optional[MatchCandidate] = None
    alternatives: List[MatchCandidate] = field(default_factory=list)
    gap: float = 0.0
    confidence: float = 0.0
    model_used: str = ""             # shown in the audit log / dashboard
    embed_score: float = 0.0
    rerank_score: float = 0.0
    source: str = ""                 # "embed+rerank" or "rerank"


def _build_candidate_text(c: Catalogue) -> str:
    """Combine name + aliases into one text for matching."""
    return " | ".join([c.name] + c.get_aliases())


def _combined_scores(raw_text: str, candidates: List[str]) -> Tuple[List[float], str]:
    """Embed + rerank, combined into one confidence per candidate."""
    embed = sie.encode(raw_text)
    rerank = sie.rerank(raw_text, candidates)
    rerank_scores = list(rerank.data.get("scores", []))
    dense = embed.data.get("dense") or []

    embed_scores = []
    if dense and any(dense):
        for candidate in candidates:
            candidate_dense = (sie.encode(candidate).data.get("dense") or [])
            embed_scores.append(
                cosine_similarity(dense, candidate_dense) if candidate_dense else 0.0
            )

    if embed_scores and len(embed_scores) == len(rerank_scores):
        # The cross-encoder is the stronger signal for messy Hinglish spellings;
        # embeddings still contribute semantic similarity (typos, synonyms).
        scores = [0.4 * e + 0.6 * r for e, r in zip(embed_scores, rerank_scores)]
        source = "embed+rerank"
    else:
        scores = rerank_scores
        source = "rerank"

    model_used = (
        f"{getattr(embed, 'model', settings.EMBED_MODEL)} + "
        f"{getattr(rerank, 'model', settings.RERANK_MODEL)}"
    )
    if getattr(embed, "mock", False) or getattr(rerank, "mock", False):
        model_used += " (mock)"
    return scores, model_used + f" [{source}]"


def _status(score: float, gap: float) -> str:
    if score >= settings.MATCH_ACCEPT_SCORE and gap >= settings.MATCH_GAP_MIN:
        return "matched"
    if score >= settings.MATCH_REJECT_SCORE:
        return "ask"
    return "no_match"


def match_item(session: Session, raw_text: str) -> MatchResult:
    """Match one item phrase to a catalogue SKU using EMBED + RERANK."""
    catalogue = session.exec(
        select(Catalogue).where(Catalogue.is_active == True)  # noqa: E712
    ).all()
    if not catalogue:
        return MatchResult(status="no_match", confidence=0.0)

    candidate_texts = [_build_candidate_text(c) for c in catalogue]
    scores, model_used = _combined_scores(raw_text, candidate_texts)

    scored = sorted(zip(catalogue, scores), key=lambda x: x[1], reverse=True)[:settings.TOP_K]
    if not scored:
        return MatchResult(status="no_match", confidence=0.0, model_used=model_used)

    top_cat, top_score = scored[0]
    best = MatchCandidate(sku=top_cat.sku, name=top_cat.name, score=top_score)
    alternatives = [
        MatchCandidate(sku=c.sku, name=c.name, score=s)
        for c, s in scored[1:3]
    ]
    gap = top_score - (scored[1][1] if len(scored) > 1 else 0.0)

    return MatchResult(
        status=_status(top_score, gap),
        best=best,
        alternatives=alternatives,
        gap=round(gap, 3),
        confidence=round(top_score, 3),
        model_used=model_used,
        source=model_used.split("[")[-1].rstrip("]"),
    )


def match_buyer(session: Session, raw_name: str) -> MatchResult:
    """Match a buyer name/shop to a customer using EMBED + RERANK."""
    if not raw_name:
        return MatchResult(status="no_match", confidence=0.0)

    customers = session.exec(
        select(Customer).where(Customer.is_active == True)  # noqa: E712
    ).all()
    if not customers:
        return MatchResult(status="no_match", confidence=0.0)

    candidate_texts = [" | ".join([c.name] + c.get_aliases()) for c in customers]
    scores, model_used = _combined_scores(raw_name, candidate_texts)
    scored = sorted(zip(customers, scores), key=lambda x: x[1], reverse=True)
    if not scored:
        return MatchResult(status="no_match", confidence=0.0, model_used=model_used)

    top_cust, top_score = scored[0]
    best = MatchCandidate(sku=top_cust.id, name=top_cust.name, score=top_score)
    alternatives = [
        MatchCandidate(sku=c.id, name=c.name, score=s)
        for c, s in scored[1:3]
    ]
    gap = top_score - (scored[1][1] if len(scored) > 1 else 0.0)

    return MatchResult(
        status=_status(top_score, gap),
        best=best,
        alternatives=alternatives,
        gap=round(gap, 3),
        confidence=round(top_score, 3),
        model_used=model_used,
        source=model_used.split("[")[-1].rstrip("]"),
    )


# ── Repeat orders ("same as last time") ──────────────────────────────────────

_REPEAT_REQUEST = re.compile(
    r"same as last time|same as before|jaise pehle|जैसे पहले|पिछले जैसा|"
    r"আগের মতো|repeat order|usual order|regular order|apna usual",
    re.IGNORECASE,
)


def is_repeat_request(text: str) -> bool:
    return bool(_REPEAT_REQUEST.search(text or ""))


def match_repeat_order(
    session: Session,
    customer_id: str,
    text: str,
    exclude_order_id: Optional[str] = None,
    limit: int = 10,
) -> Optional[dict]:
    """Find the most similar past order with SIE and reuse its line items."""
    if not customer_id or not is_repeat_request(text):
        return None

    stmt = (
        select(Order)
        .where(
            Order.customer_id == customer_id,
            Order.session_id == get_session_id(session),
            Order.status.not_in([OrderStatus.cancelled, OrderStatus.rejected]),
        )
        .order_by(Order.created_at.desc())
        .limit(limit)
    )
    if exclude_order_id:
        stmt = stmt.where(Order.id != exclude_order_id)

    history = []
    for order in session.exec(stmt).all():
        items = session.exec(
            select(OrderItem).where(
                OrderItem.order_id == order.id,
                OrderItem.sku.is_not(None),
            )
        ).all()
        if not items:
            continue
        summary = f"Order {order.id}: " + ", ".join(
            f"{item.name or item.sku} {item.qty_requested:g} {item.unit or ''}"
            for item in items
        )
        history.append((order, items, summary))

    if not history:
        return None

    scores, model_used = _combined_scores(text, [h[2] for h in history])
    best_index = max(range(len(scores)), key=lambda i: scores[i])
    confidence = round(scores[best_index], 3)
    # A repeat request has no item hints ("same as last time"), so its text is
    # only loosely similar to the past order summary. Rank with SIE, but use
    # the reject threshold; ties naturally favour the most recent order.
    if confidence < settings.REPEAT_MATCH_MIN_SCORE:
        return None

    order, items, summary = history[best_index]
    return {
        "order_id": order.id,
        "summary": summary,
        "confidence": confidence,
        "model_used": model_used,
        "items": [
            {
                "name": item.name or item.sku,
                "sku": item.sku,
                "qty": item.qty_requested,
                "unit": item.unit or "unit",
            }
            for item in items
        ],
    }
