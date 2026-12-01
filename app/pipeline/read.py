"""
Step 2: READ — Convert voice / image / pdf input into plain text.
Everything that comes out of this step is text + a confidence number.
"""

import logging
from dataclasses import dataclass, field
from typing import List, Optional

from app.sie_client import sie
from app.config import settings

logger = logging.getLogger("read")


@dataclass
class ReadResult:
    text: str
    confidence: float
    low_confidence_lines: List[dict] = field(default_factory=list)
    language: str = "hi-en"
    model_used: str = ""
    latency_ms: int = 0


def read_text(content: str) -> ReadResult:
    """Plain text: nothing to do."""
    return ReadResult(text=content, confidence=1.0, model_used="none")


def read_voice(audio_path: str) -> ReadResult:
    """Voice note → transcript via SIE speech-to-text."""
    res = sie.transcribe(audio_path)
    data = res.data
    low_lines = [
        s for s in data.get("segments", [])
        if s.get("confidence", 1.0) < settings.READ_CONFIDENCE_THRESHOLD
    ]
    return ReadResult(
        text=data.get("transcript", ""),
        confidence=data.get("asr_confidence", 0.0),
        low_confidence_lines=low_lines,
        language=data.get("language", "hi-en"),
        model_used=res.model,
        latency_ms=res.latency_ms,
    )


def read_image(image_path: str) -> ReadResult:
    """Photo of handwritten/printed list → text via SIE OCR."""
    res = sie.ocr(image_path)
    data = res.data
    low_lines = [
        ln for ln in data.get("lines", [])
        if ln.get("confidence", 1.0) < settings.READ_CONFIDENCE_THRESHOLD
    ]
    return ReadResult(
        text=data.get("text", ""),
        confidence=data.get("ocr_confidence", 0.0),
        low_confidence_lines=low_lines,
        model_used=res.model,
        latency_ms=res.latency_ms,
    )


def read_pdf(pdf_path: str) -> ReadResult:
    """PDF purchase order → markdown via SIE doc model."""
    res = sie.doc_to_markdown(pdf_path)
    data = res.data
    return ReadResult(
        text=data.get("markdown", ""),
        confidence=data.get("confidence", 0.9),
        model_used=res.model,
        latency_ms=res.latency_ms,
    )


def read_message(msg_type: str, content: str = None, file_path: str = None) -> ReadResult:
    """Route to the right reader based on type."""
    if msg_type == "text":
        return read_text(content or "")
    if msg_type == "voice" and file_path:
        return read_voice(file_path)
    if msg_type == "image" and file_path:
        return read_image(file_path)
    if msg_type == "pdf" and file_path:
        return read_pdf(file_path)
    # Fallback: treat content as text
    return read_text(content or "")
