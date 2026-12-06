"""
Step 1: INGEST — Detect message type and store the original.
No AI here — plain code.
"""

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.database import get_session_id

def detect_type(type_str: str, filename: Optional[str] = None) -> str:
    """Confirm/normalize the message type. Filenames can override the declared type."""
    t = (type_str or "").strip().lower()
    if filename:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext in ("wav", "mp3", "m4a", "ogg", "opus", "aac", "3gp", "amr"):
            t = "voice"
        elif ext in ("jpg", "jpeg", "png", "webp", "bmp", "heic"):
            t = "image"
        elif ext in ("pdf",):
            t = "pdf"
    allowed = {"text", "voice", "image", "pdf", "payment_export"}
    return t if t in allowed else "text"


def make_message_hash(buyer: str, text: str | bytes) -> str:
    """Create a stable hash of a buyer and normalized text or uploaded bytes."""
    buyer_key = " ".join((buyer or "").split()).casefold()
    if isinstance(text, bytes):
        content_key = text
    else:
        content_key = " ".join((text or "").split()).casefold().encode("utf-8")
    return hashlib.sha256(buyer_key.encode("utf-8") + b"|" + content_key).hexdigest()


def is_duplicate(
    session,
    message_hash: str,
    now: Optional[datetime] = None,
) -> bool:
    """Check whether the same buyer/content was received in the past two hours."""
    from sqlmodel import select
    from app.models import Order

    current_time = now or datetime.now(timezone.utc)
    cutoff = current_time - timedelta(hours=2)
    stmt = select(Order).where(
        Order.message_hash == message_hash,
        Order.session_id == get_session_id(session),
        Order.created_at >= cutoff,
        Order.created_at <= current_time,
    )
    return session.exec(stmt).first() is not None

