"""
Step 5: MATCH — Map raw item text / buyer names to real SKUs / customers.

Pipeline: embed → top-k candidates → rerank → confidence score → thresholds.

Thresholds (from config.py):
  score >= 0.80 AND gap to 2nd >= 0.10 → accept silently
  0.50 <= score < 0.80 OR gap < 0.10   → ASK buyer to choose
  score < 0.50                         → no match, never auto-pick
"""

import logging
from dataclasses import dataclass, field
from typing import List, Optional

from sqlmodel import Session, select
from app.sie_client import sie
from app.config import settings
from app.models import Catalogue, Customer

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


def _build_candidate_text(c: Catalogue) -> str:
    """Combine name + aliases into one text for matching."""
    parts = [c.name] + c.get_aliases()
    return " | ".join(parts)


def match_item(session: Session, raw_text: str) -> MatchResult:
    """Match one item phrase to a catalogue SKU."""
    # 1. Get all active catalogue items
    catalogue = session.exec(
        select(Catalogue).where(Catalogue.is_active == True)  # noqa: E712
    ).all()
    if not catalogue:
        return MatchResult(status="no_match", confidence=0.0)

    # 2. Build candidate strings
    candidate_texts = [_build_candidate_text(c) for c in catalogue]

    # 3. Embed the query (SIE bge-m3)
    embed_result = sie.encode(raw_text)

    # 4. Rerank top-k candidates (SIE Qwen3 Reranker)
    rerank_result = sie.rerank(raw_text, candidate_texts)
    scores = rerank_result.data.get("scores", [])

    # 5. Sort candidates by score
    scored = sorted(
        zip(catalogue, scores), key=lambda x: x[1], reverse=True
    )[: settings.TOP_K]

    if not scored:
        return MatchResult(status="no_match", confidence=0.0)

    top_cat, top_score = scored[0]
    best = MatchCandidate(sku=top_cat.sku, name=top_cat.name, score=top_score)

    alternatives = [
        MatchCandidate(sku=c.sku, name=c.name, score=s)
        for c, s in scored[1:3]  # show up to 2 alternatives
    ]
    gap = top_score - (scored[1][1] if len(scored) > 1 else 0.0)

    # 6. Apply threshold rules
    if top_score >= settings.MATCH_ACCEPT_SCORE and gap >= settings.MATCH_GAP_MIN:
        status = "matched"
    elif top_score >= settings.MATCH_REJECT_SCORE:
        status = "ask"
    else:
        status = "no_match"

    return MatchResult(
        status=status,
        best=best,
        alternatives=alternatives,
        gap=round(gap, 3),
        confidence=top_score,
    )


def match_buyer(session: Session, raw_name: str) -> MatchResult:
    """Match buyer name/shop to a customer record."""
    if not raw_name:
        return MatchResult(status="no_match", confidence=0.0)

    customers = session.exec(
        select(Customer).where(Customer.is_active == True)  # noqa: E712
    ).all()
    if not customers:
        return MatchResult(status="no_match", confidence=0.0)

    def customer_text(c: Customer) -> str:
        return " | ".join([c.name] + c.get_aliases())

    candidate_texts = [customer_text(c) for c in customers]
    rerank_result = sie.rerank(raw_name, candidate_texts)
    scores = rerank_result.data.get("scores", [])

    scored = sorted(zip(customers, scores), key=lambda x: x[1], reverse=True)

    if not scored:
        return MatchResult(status="no_match", confidence=0.0)

    top_cust, top_score = scored[0]

    # Wrap the customer as a pseudo-candidate (sku = customer id)
    best = MatchCandidate(sku=top_cust.id, name=top_cust.name, score=top_score)
    alternatives = [
        MatchCandidate(sku=c.id, name=c.name, score=s)
        for c, s in scored[1:3]
    ]
    gap = top_score - (scored[1][1] if len(scored) > 1 else 0.0)

    if top_score >= settings.MATCH_ACCEPT_SCORE and gap >= settings.MATCH_GAP_MIN:
        status = "matched"
    elif top_score >= settings.MATCH_REJECT_SCORE:
        status = "ask"
    else:
        status = "no_match"

    return MatchResult(
        status=status,
        best=best,
        alternatives=alternatives,
        gap=round(gap, 3),
        confidence=top_score,
    )
