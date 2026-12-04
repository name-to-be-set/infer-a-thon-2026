"""
config.py — All thresholds, rules, and constants in ONE place.
Change anything here and it reflects everywhere + on the dashboard.
"""

from pydantic_settings import BaseSettings
from typing import Optional
import os


class Settings(BaseSettings):
    # ── SIE Serverless ────────────────────────────────────────────────────────
    SIE_API_KEY: str = ""
    SIE_BASE_URL: str = "https://api.superlinked.com"

    # ── Optional frontier LLM ─────────────────────────────────────────────────
    OPENAI_API_KEY: Optional[str] = None
    LLM_MODEL: str = "gpt-4o-mini"
    OPENAI_TRANSCRIPTION_MODEL: str = "whisper-1"

    # ── Database ──────────────────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite:///./orders.db"
    DEBUG: bool = True

    # ── SIE Model Names ───────────────────────────────────────────────────────
    EMBED_MODEL: str = "BAAI/bge-m3"
    RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"
    OCR_MODEL: str = "lightonocr"
    PDF_MODEL: str = "docling"
    EXTRACT_MODEL: str = "urchade/gliner_multi-v2.1"
    SPEECH_MODEL: str = "nvidia/parakeet-tdt-0.6b-v3"
    GUARD_MODEL: str = "granite-guardian-2b"
    GENERATE_MODEL: str = "Qwen/Qwen3-4B-Instruct-2507"

    # ── Matching Thresholds ───────────────────────────────────────────────────
    # Score >= MATCH_ACCEPT and gap to 2nd place >= MATCH_GAP → accept silently
    MATCH_ACCEPT_SCORE: float = 0.80
    MATCH_GAP_MIN: float = 0.10
    # Score in this range, or gap too small → ask buyer
    MATCH_ASK_SCORE_LOW: float = 0.50
    MATCH_ASK_SCORE_HIGH: float = 0.80
    # Score below this → no match, never auto-pick
    MATCH_REJECT_SCORE: float = 0.50
    # How many candidates to fetch before reranking
    TOP_K: int = 5

    # ── Confidence Thresholds for Read step ──────────────────────────────────
    # OCR or speech segment confidence below this → flag for human check
    READ_CONFIDENCE_THRESHOLD: float = 0.70

    # ── Guard Thresholds ─────────────────────────────────────────────────────
    # If guard model returns prob_unsafe above this → block the message
    GUARD_UNSAFE_THRESHOLD: float = 0.30

    # ── Business Rules ────────────────────────────────────────────────────────
    # Invoices overdue 45 days or more → HOLD order for owner approval
    OVERDUE_DAYS_LIMIT: int = 45
    # Minimum order value (INR) — below this → ASK to add items
    MIN_ORDER_VALUE: float = 200.0
    # Low stock threshold per SKU is in the catalogue; this is the global fallback
    DEFAULT_LOW_STOCK_THRESHOLD: int = 5
    # Orders above this value always need the shopkeeper's approval.
    LARGE_ORDER_LIMIT: float = 5000.0
    # Partner used when creating a delivery request after approval.
    DELIVERY_PARTNER: str = "Local Delivery Partner"
    # "Same as last time" has no item hints, so its similarity to a past order
    # summary is naturally weaker than a normal item match.
    REPEAT_MATCH_MIN_SCORE: float = 0.40

    # ── SIE Client Retry Settings ─────────────────────────────────────────────
    SIE_MAX_RETRIES: int = 3
    SIE_RETRY_WAIT_MIN: float = 1.0
    SIE_RETRY_WAIT_MAX: float = 10.0
    SIE_TIMEOUT_SECONDS: float = 30.0

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


settings = Settings()
