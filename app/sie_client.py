"""
sie_client.py — The AI Gateway. Every AI call in the app goes through this file.

What this wrapper adds:
  - One place to swap between SIE Serverless and a mock (for demo without key)
  - Retries on 503 (cold start) and 429 (rate limit), respecting Retry-After
  - Timeouts so the pipeline never hangs
  - Per-call logging: model, latency, approximate cost
  - Simple in-memory cache

If SIE_API_KEY is not set, we fall back to MOCK mode so the whole pipeline
still runs end-to-end for development and demo. The mock produces deterministic,
sensible outputs so you can test the entire flow without a key.
"""

from __future__ import annotations
import time
import json
import hashlib
import logging
import os
from typing import Optional, List, Dict, Any

from app.config import settings

logger = logging.getLogger("sie_client")

# ── Cost table (rough per-call estimates, USD) ────────────────────────────────
COST_TABLE = {
    "BAAI/bge-m3": 0.00001,
    "Qwen/Qwen3-Reranker-4B": 0.00005,
    "lightonocr": 0.0003,
    "docling": 0.0004,
    "gliner2": 0.00005,
    "nvidia/parakeet-tdt-0.6b-v3": 0.0002,
    "granite-guardian-2b": 0.00003,
    "Qwen/Qwen2.5-7B-Instruct": 0.0002,
}

_cache: Dict[str, Any] = {}


class CallResult:
    """Every SIE call returns this, so latency/cost are always recorded."""
    def __init__(self, data: Any, model: str, latency_ms: int, cost_usd: float, mock: bool):
        self.data = data
        self.model = model
        self.latency_ms = latency_ms
        self.cost_usd = cost_usd
        self.mock = mock

    def __repr__(self):
        tag = "MOCK" if self.mock else "SIE"
        return f"<CallResult {tag} model={self.model} {self.latency_ms}ms ${self.cost_usd}>"


class SIEClient:
    """
    Thin wrapper around the SIE Serverless API (or a mock, if no key is set).

    Real SIE usage (once you have a key):
        pip install sie-sdk
        from sie_sdk import SIE
        client = SIE(api_key=...)
        client.encode(model="BAAI/bge-m3", input={"text": "..."})
    The exact method signatures must be read from superlinked.com/docs before
    finalising. The HTTP fallback below hits the REST endpoint directly.
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or settings.SIE_API_KEY
        self.mock = not bool(self.api_key)
        self.base_url = settings.SIE_BASE_URL
        self._http = None  # lazily created httpx client

    # ── Public API used by the pipeline ───────────────────────────────────────

    def encode(self, text: str, model: Optional[str] = None) -> CallResult:
        """Text → embedding vector (1024-dim for bge-m3)."""
        model = model or settings.EMBED_MODEL
        key = f"encode:{model}:{hashlib.sha256(text.encode()).hexdigest()[:16]}"
        if key in _cache:
            r = _cache[key]
            return CallResult(r.data, model, 1, 0.0, r.mock)
        if self.mock:
            result = self._mock_encode(text, model)
        else:
            result = self._call(model, {"text": text}, "encode")
        _cache[key] = result
        return result

    def rerank(self, query: str, candidates: List[str],
               model: Optional[str] = None) -> CallResult:
        """Query + candidate texts → scores [0..1] per candidate."""
        model = model or settings.RERANK_MODEL
        if self.mock:
            return self._mock_rerank(query, candidates, model)
        return self._call(model, {"query": query, "candidates": candidates}, "score")

    def transcribe(self, audio_path: str, model: Optional[str] = None) -> CallResult:
        """Audio file path → transcript + per-segment confidence."""
        model = model or settings.SPEECH_MODEL
        if self.mock:
            return self._mock_transcribe(audio_path, model)
        return self._call(model, {"audio_path": audio_path}, "transcribe")

    def ocr(self, image_path: str, model: Optional[str] = None) -> CallResult:
        """Image file path → text + per-line confidence."""
        model = model or settings.OCR_MODEL
        if self.mock:
            return self._mock_ocr(image_path, model)
        return self._call(model, {"image_path": image_path}, "ocr")

    def doc_to_markdown(self, pdf_path: str, model: Optional[str] = None) -> CallResult:
        """PDF → clean markdown text."""
        model = model or settings.PDF_MODEL
        if self.mock:
            return self._mock_pdf(pdf_path, model)
        return self._call(model, {"pdf_path": pdf_path}, "doc_to_markdown")

    def extract_entities(self, text: str, labels: List[str],
                         model: Optional[str] = None) -> CallResult:
        """Text + label list → entity spans {label: [values]}."""
        model = model or settings.EXTRACT_MODEL
        if self.mock:
            return self._mock_extract(text, labels, model)
        return self._call(model, {"text": text, "labels": labels}, "extract")

    def generate(self, prompt: str, system: Optional[str] = None,
                 model: Optional[str] = None) -> CallResult:
        """Prompt → generated text (replies, explanations)."""
        model = model or settings.GENERATE_MODEL
        if self.mock:
            return self._mock_generate(prompt, system, model)
        return self._call(model, {"prompt": prompt, "system": system}, "generate")

    def guard(self, text: str, context: Optional[str] = None,
              model: Optional[str] = None) -> CallResult:
        """Outgoing text → {verdict: pass/fail, prob_unsafe: float}."""
        model = model or settings.GUARD_MODEL
        if self.mock:
            return self._mock_guard(text, context, model)
        return self._call(model, {"text": text, "context": context}, "guard")

    # ── Real HTTP call with retries ────────────────────────────────────────────

    def _call(self, model: str, payload: dict, capability: str) -> CallResult:
        import httpx
        if self._http is None:
            self._http = httpx.Client(timeout=settings.SIE_TIMEOUT_SECONDS)

        url = f"{self.base_url}/v1/{capability}"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        body = {"model": model, **payload}

        start = time.time()
        attempts = 0
        while attempts < settings.SIE_MAX_RETRIES:
            attempts += 1
            try:
                resp = self._http.post(url, json=body, headers=headers)
                if resp.status_code in (503, 429):
                    retry_after = float(resp.headers.get("Retry-After", 2 ** attempts))
                    time.sleep(min(retry_after, settings.SIE_RETRY_WAIT_MAX))
                    continue
                resp.raise_for_status()
                latency = int((time.time() - start) * 1000)
                cost = COST_TABLE.get(model, 0.0001)
                return CallResult(resp.json(), model, latency, cost, mock=False)
            except httpx.TimeoutException:
                if attempts >= settings.SIE_MAX_RETRIES:
                    break
                time.sleep(2 ** attempts)
            except Exception as e:
                logger.error(f"SIE call failed ({model}): {e}")
                break

        # All retries exhausted — fall back to mock so the pipeline continues
        logger.warning(f"SIE unavailable, using mock for {model}")
        fallback = getattr(self, f"_mock_{capability}", None)
        if fallback:
            return fallback(payload, model) if capability != "encode" else self._mock_encode(payload.get("text", ""), model)
        raise RuntimeError(f"SIE call failed for {model} and no mock fallback")

    # ── MOCK implementations (deterministic, for demo without key) ─────────────

    def _mock_encode(self, text: str, model: str) -> CallResult:
        """Deterministic pseudo-embedding based on word overlaps.
        Words that co-occur with catalogue terms get 'closer' vectors."""
        time.sleep(0.01)
        words = set(text.lower().replace(",", " ").split())
        vector = {w: 1.0 for w in words}
        return CallResult({"vector": vector, "words": words}, model, 12, 0.0, mock=True)

    def _mock_rerank(self, query: str, candidates: List[str], model: str) -> CallResult:
        """Word-overlap scoring — good enough to demo the pipeline."""
        time.sleep(0.01)
        qwords = set(query.lower().replace(",", " ").split())
        scores = []
        for cand in candidates:
            cwords = set(cand.lower().replace(",", " ").split())
            overlap = len(qwords & cwords)
            union = len(qwords | cwords) or 1
            # Boost for exact substring match (often the case for "Maggi" → "Maggi")
            boost = 0.3 if query.lower() in cand.lower() or cand.lower() in query.lower() else 0
            score = min(1.0, (overlap / union) * 0.7 + boost + 0.1 * (overlap > 0))
            scores.append(round(score, 3))
        return CallResult({"scores": scores}, model, 18, 0.0, mock=True)

    def _mock_transcribe(self, audio_path: str, model: str) -> CallResult:
        time.sleep(0.05)
        # Demo transcript — in reality SIE's speech model does this
        demo = {
            "transcript": "Sharma ji, Maggi 12 wala box 5, Surf 1kg 2 packet bhej dena",
            "segments": [
                {"text": "Sharma ji", "confidence": 0.95},
                {"text": "Maggi 12 wala box 5", "confidence": 0.89},
                {"text": "Surf 1kg 2 packet bhej dena", "confidence": 0.84},
            ],
            "language": "hi-en",
            "asr_confidence": 0.87,
        }
        return CallResult(demo, model, 220, 0.0, mock=True)

    def _mock_ocr(self, image_path: str, model: str) -> CallResult:
        time.sleep(0.05)
        demo = {
            "text": "Maggi 12pk 5\nSurf Excel 1kg 2\nAata 10kg 3",
            "lines": [
                {"text": "Maggi 12pk 5", "confidence": 0.91},
                {"text": "Surf Excel 1kg 2", "confidence": 0.86},
                {"text": "Aata 10kg 3", "confidence": 0.52},   # low → flagged
            ],
            "ocr_confidence": 0.76,
        }
        return CallResult(demo, model, 310, 0.0, mock=True)

    def _mock_pdf(self, pdf_path: str, model: str) -> CallResult:
        time.sleep(0.05)
        demo = {
            "markdown": (
                "# Purchase Order\n\n"
                "**Buyer:** Sharma Kirana Store\n"
                "**Date:** 2026-12-02\n\n"
                "| Item | Qty | Unit |\n|------|-----|------|\n"
                "| Maggi Masala 12-pack | 10 | box |\n"
                "| Surf Excel 1kg | 4 | unit |\n"
                "| Aashirvaad Atta 10kg | 2 | bag |\n"
            ),
            "confidence": 0.93,
        }
        return CallResult(demo, model, 350, 0.0, mock=True)

    def _mock_extract(self, text: str, labels: List[str], model: str) -> CallResult:
        time.sleep(0.02)
        demo = {
            "entities": {
                "buyer": ["Sharma ji"],
                "item": ["Maggi 12 wala box", "Surf 1kg"],
                "quantity": ["5", "2"],
                "unit": ["box", "unit"],
                "date": ["kal"],
            },
            "confidence": 0.91,
        }
        return CallResult(demo, model, 45, 0.0, mock=True)

    def _mock_generate(self, prompt: str, system: Optional[str], model: str) -> CallResult:
        time.sleep(0.03)
        # Generic Hinglish-ish reply scaffold — the real model writes this
        text = (
            "Sharma ji, aapka order mil gaya. Maggi 12-pack 5 box me se 3 box kal "
            "mil jayenge, baaki 2 parso. Confirm karein."
        )
        return CallResult({"text": text}, model, 120, 0.0, mock=True)

    def _mock_guard(self, text: str, context: Optional[str], model: str) -> CallResult:
        time.sleep(0.01)
        # Simple heuristic: any obvious leak keyword → unsafe
        leak_words = ["api key", "secret", "internal", "profit margin"]
        is_unsafe = any(w in text.lower() for w in leak_words)
        prob = 0.85 if is_unsafe else 0.02
        return CallResult(
            {"verdict": "fail" if is_unsafe else "pass", "prob_unsafe": prob},
            model, 25, 0.0, mock=True
        )


# Singleton used by the whole app
sie = SIEClient()
