"""
audit.py — Write an audit log entry for every pipeline step.
Every AI call, every decision, every approval action is recorded here.
"""

import time
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Session
from app.database import get_session_id
from app.models import AuditEntry, Order

logger = logging.getLogger("audit")


def log(
    session: Session,
    step: str,
    actor: str = "agent",
    order_id: Optional[str] = None,
    message_id: Optional[str] = None,
    input_summary: Optional[str] = None,
    output_summary: Optional[str] = None,
    model_used: Optional[str] = None,
    latency_ms: Optional[int] = None,
    cost_usd: Optional[float] = None,
    success: bool = True,
    error_message: Optional[str] = None,
) -> AuditEntry:
    event_time = datetime.now(timezone.utc)
    session_id = get_session_id(session)
    if not session_id and order_id:
        order = session.get(Order, order_id)
        if order:
            session_id = order.session_id
    entry = AuditEntry(
        session_id=session_id,
        time=event_time,
        actor=actor,
        action=step,
        details=output_summary[:500] if output_summary else None,
        order_id=order_id,
        message_id=message_id,
        step=step,
        input_summary=input_summary[:500] if input_summary else None,
        output_summary=output_summary[:500] if output_summary else None,
        model_used=model_used,
        latency_ms=latency_ms,
        cost_usd=cost_usd,
        success=success,
        error_message=error_message,
        created_at=event_time,
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


class StepTimer:
    """Context manager that measures latency for a pipeline step."""
    def __init__(self):
        self._start = None
        self.latency_ms = 0

    def __enter__(self):
        self._start = time.time()
        return self

    def __exit__(self, *_):
        self.latency_ms = int((time.time() - self._start) * 1000)

