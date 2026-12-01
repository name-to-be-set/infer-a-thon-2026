"""
Step 1: INGEST — Detect message type and store the original.
No AI here — plain code.
"""

import hashlib
from datetime import datetime, timezone
from typing import Optional


def detect_type(type_str: str, filename: Optional[str] = None) -> str:
    """Confirm/normalize the message type. Filenames can override the declared type."""
    t = (type_str or "").lower()
    if filename:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if ext in ("wav", "mp3", "m4a", "ogg"):
            t = "voice"
        elif ext in ("jpg", "jpeg", "png", "webp", "bmp"):
            t = "image"
        elif ext in ("pdf",):
            t = "pdf"
    allowed = {"text", "voice", "image", "pdf", "payment_export"}
    return t if t in allowed else "text"


def make_message_hash(buyer: str, text: str, hour_window: int = 2) -> str:
    """Hash of buyer + text + hour bucket → duplicate detection."""
    hour_bucket = datetime.now(timezone.utc).hour // hour_window
    raw = f"{buyer.strip().lower()}|{text.strip().lower()}|{hour_bucket}"
    return hashlib.sha256(raw.encode()).hexdigest()


def is_duplicate(session, message_hash: str) -> bool:
    """Check if an order with the same hash already exists today."""
    from sqlmodel import select
    from app.models import Order
    stmt = select(Order).where(Order.message_hash == message_hash)
    return session.exec(stmt).first() is not None

