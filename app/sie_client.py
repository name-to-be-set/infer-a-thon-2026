"""
sie_client.py — The AI Gateway. Every AI call in the app goes through this file.

Live mode (SIE_API_KEY set): uses the official `sie-sdk` against SIE Serverless.
  - encode    -> BAAI/bge-m3 (1024-dim embeddings, multilingual)
  - rerank    -> BAAI/bge-reranker-v2-m3 (cross-encoder; logits mapped to 0..1)
  - extract   -> urchade/gliner_multi-v2.1 (zero-shot NER, 100+ languages)
  - generate  -> Qwen/Qwen3-4B-Instruct-2507 (chat completions)
Speech uses OpenAI transcription when configured and otherwise falls back to a
deterministic mock. OCR, PDF and guard remain mocked until their Serverless
routes are wired; AI call failures fall back to mock so the pipeline can finish.

Mock mode (no key): everything simulated, pipeline fully testable.
"""

from __future__ import annotations
import time
import json
import hashlib
import logging
import math
import os
import re
from typing import Optional, List, Dict, Any

import httpx

from app.config import settings

logger = logging.getLogger("sie_client")

COST_TABLE = {
    "BAAI/bge-m3": 0.00001,
    "BAAI/bge-reranker-v2-m3": 0.00005,
    "urchade/gliner_multi-v2.1": 0.00005,
    "Qwen/Qwen3-4B-Instruct-2507": 0.0002,
    "lightonocr": 0.0003,
    "docling": 0.0004,
    "nvidia/parakeet-tdt-0.6b-v3": 0.0002,
    "granite-guardian-2b": 0.00003,
}

_cache: Dict[str, Any] = {}


def text_features(text: str, dims: int = 64) -> List[float]:
    """Deterministic character/word n-gram vector used in MOCK mode.

    Character grams let 'magi' match 'maggi' and 'exel' match 'excel' without
    any network call. The real bge-m3 endpoint returns dense vectors instead.
    """
    cleaned = re.sub(r"[^\w\s]+", " ", text.casefold())
    vector = [0.0] * dims
    for token in cleaned.split():
        for n in (2, 3):
            for i in range(max(0, len(token) - n + 1)):
                gram = token[i:i + n]
                bucket = int(hashlib.md5(gram.encode("utf-8")).hexdigest()[:8], 16) % dims
                vector[bucket] += 1.0
        bucket = int(hashlib.md5(token.encode("utf-8")).hexdigest()[:8], 16) % dims
        vector[bucket] += 2.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def cosine_similarity(left: List[float], right: List[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right))))


class CallResult:
    def __init__(self, data: Any, model: str, latency_ms: int, cost_usd: float, mock: bool):
        self.data = data
        self.model = model
        self.latency_ms = latency_ms
        self.cost_usd = cost_usd
        self.mock = mock

    def __repr__(self):
        tag = "MOCK" if self.mock else "SIE"
        return f"<CallResult {tag} model={self.model} {self.latency_ms}ms ${self.cost_usd}>"


class SIEGateway:
    """One object the whole app talks to. SDK-backed when a key exists."""

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or settings.SIE_API_KEY
        self.sdk = None
        if self.api_key:
            try:
                from sie_sdk import SIEClient
                # No base_url -> SIE Serverless; SDK reads routing + retries
                self.sdk = SIEClient(api_key=self.api_key, timeout_s=60)
                logger.info("SIE SDK initialised in serverless mode")
            except Exception as e:
                logger.error(f"Could not init SIE SDK: {e}")

    @property
    def live(self) -> bool:
        return self.sdk is not None

    # ── helpers ────────────────────────────────────────────────────────────

    def _sig(self, x: float) -> float:
        """Map cross-encoder logits to a 0..1 confidence."""
        try:
            return 1.0 / (1.0 + math.exp(-float(x)))
        except (ValueError, OverflowError):
            return 0.5

    def _cost(self, model: str) -> float:
        return COST_TABLE.get(model, 0.0001)

    # ── Public API used by the pipeline ─────────────────────────────────────

    def encode(self, text: str, model: Optional[str] = None) -> CallResult:
        """Text -> {'dense': [floats]} via bge-m3."""
        model = model or settings.EMBED_MODEL
        key = f"enc:{hashlib.sha256(text.encode()).hexdigest()[:16]}"
        if key in _cache:
            r = _cache[key]
            return CallResult(r.data, model, 1, 0.0, r.mock)
        start = time.time()
        if self.live:
            try:
                from sie_sdk.types import Item
                res = self.sdk.encode(model, Item(text=text))
                dense = list(res["dense"])
                result = CallResult(
                    {"dense": dense}, model,
                    int((time.time() - start) * 1000), self._cost(model), mock=False,
                )
                _cache[key] = result
                return result
            except Exception as e:
                logger.warning(f"encode failed ({model}): {e} — mock fallback")
        return self._mock_encode(text, model)

    def rerank(self, query: str, candidates: List[str],
               model: Optional[str] = None) -> CallResult:
        """Query + candidates -> {'scores': [0..1 per candidate]}."""
        model = model or settings.RERANK_MODEL
        start = time.time()
        if self.live:
            try:
                from sie_sdk.types import Item
                res = self.sdk.score(
                    model,
                    Item(text=query),
                    [Item(text=c) for c in candidates],
                )
                # entries sorted by rank; map back to candidate order
                scores = [self._sig(e["score"]) for e in res["scores"]]
                return CallResult(
                    {"scores": scores}, model,
                    int((time.time() - start) * 1000), self._cost(model), mock=False,
                )
            except Exception as e:
                logger.warning(f"rerank failed ({model}): {e} — mock fallback")
        return self._mock_rerank(query, candidates, model)

    def extract_entities(self, text: str, labels: List[str],
                         model: Optional[str] = None) -> CallResult:
        """Text + labels -> {'entities': {label: [texts]}, 'confidence': float}."""
        model = model or settings.EXTRACT_MODEL
        start = time.time()
        if self.live:
            try:
                from sie_sdk.types import Item
                res = self.sdk.extract(model, Item(text=text), labels=labels)
                grouped: Dict[str, List[str]] = {}
                scores = []
                for ent in res.get("entities", []):
                    grouped.setdefault(ent["label"], []).append(ent["text"])
                    scores.append(float(ent.get("score", 0.8)))
                conf = sum(scores) / len(scores) if scores else 0.8
                return CallResult(
                    {"entities": grouped, "confidence": round(conf, 3)}, model,
                    int((time.time() - start) * 1000), self._cost(model), mock=False,
                )
            except Exception as e:
                logger.warning(f"extract failed ({model}): {e} — mock fallback")
        return self._mock_extract(text, labels, model)

    def generate(self, prompt: str, system: Optional[str] = None,
                 model: Optional[str] = None) -> CallResult:
        """Prompt -> {'text': str} via chat completions."""
        model = model or settings.GENERATE_MODEL
        start = time.time()
        if self.live:
            messages = []
            if system:
                messages.append({"role": "system", "content": system})
            messages.append({"role": "user", "content": prompt})
            for candidate_model in (model, "Qwen/Qwen3-4B-Instruct-2507"):
                try:
                    reply = self.sdk.chat_completions(
                        candidate_model, messages, max_tokens=250,
                        extra_body={"reasoning_effort": "none"},
                    )
                    text = reply["choices"][0]["message"]["content"]
                    return CallResult(
                        {"text": text}, candidate_model,
                        int((time.time() - start) * 1000),
                        self._cost(candidate_model), mock=False,
                    )
                except Exception as e:
                    logger.warning(f"generate failed ({candidate_model}): {e}")
        return self._mock_generate(prompt, system, model)

    def _strict_extract(
        self,
        model: str,
        item: Any,
        output_schema: Dict[str, Any],
        instruction: str,
    ) -> CallResult:
        """Run structured extraction without a mock fallback for stock changes."""
        if not self.live:
            raise RuntimeError("SIE_API_KEY is required to process stock media.")

        start = time.time()
        try:
            result = self.sdk.extract(
                model,
                item,
                output_schema=output_schema,
                instruction=instruction,
            )
        except Exception as e:
            logger.exception("Strict extraction failed (%s)", model)
            raise RuntimeError(f"SIE processing failed for {model}.") from e

        data = result.get("data") if isinstance(result, dict) else None
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except json.JSONDecodeError as e:
                raise RuntimeError("SIE returned invalid structured output.") from e
        if not isinstance(data, dict):
            raise RuntimeError("SIE returned no structured output.")

        return CallResult(
            data,
            model,
            int((time.time() - start) * 1000),
            self._cost(model),
            mock=False,
        )

    def extract_stock_report(self, text: str) -> CallResult:
        """Extract one unambiguous stock operation from the supplied report."""
        from sie_sdk.types import Item

        schema = {
            "type": "object",
            "properties": {
                "product_query": {"type": "string"},
                "quantity": {"type": "integer"},
                "action": {"type": "string", "enum": ["restock", "remove"]},
                "reason": {
                    "type": "string",
                    "enum": ["received", "damaged", "spoiled", "expired", "other"],
                },
                "supplier": {"type": "string"},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": [
                "product_query", "quantity", "action", "reason", "supplier",
                "confidence",
            ],
        }
        instruction = (
            "Read a stock report in any language. Extract exactly one product, "
            "a positive whole-number quantity, and one action: restock only when "
            "stock was clearly received; remove only for explicitly reported "
            "damaged, spoiled, expired, or otherwise unsellable stock. Do not "
            "infer facts or convert package sizes into item counts. If the report "
            "contains a negation, conflicting actions, multiple products, or any "
            "ambiguity, set product_query to an empty string, quantity to 0, and "
            "confidence below 0.85. Return only the requested structured data."
        )
        return self._strict_extract(
            settings.GENERATE_MODEL,
            Item(text=text),
            schema,
            instruction,
        )

    def transcribe_audio_bytes(
        self, audio: bytes, audio_format: str
    ) -> CallResult:
        """Transcribe an uploaded voice report without returning demo audio."""
        from sie_sdk.types import Item

        schema = {
            "type": "object",
            "properties": {"transcript": {"type": "string"}},
            "required": ["transcript"],
        }
        return self._strict_extract(
            settings.SPEECH_MODEL,
            Item(audio={"data": audio, "format": audio_format}),
            schema,
            "Transcribe the audio verbatim in its original language. Return only "
            "the transcript in the requested structured format.",
        )

    def ocr_image_bytes(self, image: bytes) -> CallResult:
        """Read visible product and report text from an uploaded image."""
        from sie_sdk.types import Item

        schema = {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        }
        return self._strict_extract(
            settings.OCR_MODEL,
            Item(images=[image]),
            schema,
            "Transcribe visible text from this image. Do not infer damage or "
            "stock quantities from appearance. Return only the text in the "
            "requested structured format.",
        )

    def transcribe(self, audio_path: str, model: Optional[str] = None) -> CallResult:
        if settings.OPENAI_API_KEY:
            start = time.time()
            try:
                with open(audio_path, "rb") as audio_file:
                    response = httpx.post(
                        "https://api.openai.com/v1/audio/transcriptions",
                        headers={
                            "Authorization": f"Bearer {settings.OPENAI_API_KEY}"
                        },
                        data={
                            "model": settings.OPENAI_TRANSCRIPTION_MODEL,
                            "response_format": "verbose_json",
                        },
                        files={
                            "file": (
                                os.path.basename(audio_path),
                                audio_file,
                                "application/octet-stream",
                            )
                        },
                        timeout=settings.SIE_TIMEOUT_SECONDS,
                    )
                response.raise_for_status()
                payload = response.json()
                segments = []
                confidences = []
                for segment in payload.get("segments", []):
                    avg_logprob = float(segment.get("avg_logprob", -1.0))
                    confidence = max(0.0, min(1.0, math.exp(min(0.0, avg_logprob))))
                    confidences.append(confidence)
                    segments.append({
                        "text": segment.get("text", ""),
                        "confidence": confidence,
                    })
                transcript = str(payload.get("text", "")).strip()
                if not transcript:
                    raise ValueError("Transcription response contained no text")
                return CallResult(
                    {
                        "transcript": transcript,
                        "segments": segments,
                        "language": payload.get("language", "hi-en"),
                        "asr_confidence": (
                            sum(confidences) / len(confidences)
                            if confidences else 0.0
                        ),
                    },
                    settings.OPENAI_TRANSCRIPTION_MODEL,
                    int((time.time() - start) * 1000),
                    self._cost(settings.OPENAI_TRANSCRIPTION_MODEL),
                    mock=False,
                )
            except Exception as e:
                logger.warning(f"OpenAI transcription failed: {e} — mock fallback")
        return self._mock_transcribe(audio_path, model or settings.SPEECH_MODEL)

    def ocr(self, image_path: str, model: Optional[str] = None) -> CallResult:
        # TODO: wire via sdk.extract(images=[bytes]) with LightOnOCR/GLM-OCR
        return self._mock_ocr(image_path, model or settings.OCR_MODEL)

    def doc_to_markdown(self, pdf_path: str, model: Optional[str] = None) -> CallResult:
        # TODO: wire via sdk.extract(document=bytes) with docling
        return self._mock_pdf(pdf_path, model or settings.PDF_MODEL)

    def guard(self, text: str, context: Optional[str] = None,
              model: Optional[str] = None) -> CallResult:
        # TODO: wire a Serverless guardrails model; heuristic for now
        return self._mock_guard(text, context, model or settings.GUARD_MODEL)

    # ── MOCK implementations (deterministic) ─────────────────────────────────

    def _mock_encode(self, text: str, model: str) -> CallResult:
        words = set(text.casefold().replace(",", " ").split())
        return CallResult(
            {"dense": text_features(text), "words": words},
            model, 12, 0.0, mock=True,
        )

    def _mock_rerank(self, query: str, candidates: List[str], model: str) -> CallResult:
        qvec = text_features(query)
        qtext = query.casefold()
        scores = []
        for cand in candidates:
            similarity = cosine_similarity(qvec, text_features(cand))
            ctext = cand.casefold()
            boost = 0.25 if (qtext in ctext or ctext in qtext) else 0.0
            scores.append(round(min(1.0, 0.08 + similarity * 0.92 + boost), 3))
        return CallResult({"scores": scores}, model, 18, 0.0, mock=True)

    def _mock_transcribe(self, audio_path: str, model: str) -> CallResult:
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
        demo = {
            "text": "Maggi 12pk 5\nSurf Excel 1kg 2\nAata 10kg 3",
            "lines": [
                {"text": "Maggi 12pk 5", "confidence": 0.91},
                {"text": "Surf Excel 1kg 2", "confidence": 0.86},
                {"text": "Aata 10kg 3", "confidence": 0.52},
            ],
            "ocr_confidence": 0.76,
        }
        return CallResult(demo, model, 310, 0.0, mock=True)

    def _mock_pdf(self, pdf_path: str, model: str) -> CallResult:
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
        text = (
            "Sharma ji, aapka order mil gaya. Maggi 12-pack 5 box me se 3 box kal "
            "mil jayenge, baaki 2 parso. Confirm karein."
        )
        return CallResult({"text": text}, model, 120, 0.0, mock=True)

    def _mock_guard(self, text: str, context: Optional[str], model: str) -> CallResult:
        leak_words = ["api key", "secret", "internal", "profit margin"]
        is_unsafe = any(w in text.lower() for w in leak_words)
        prob = 0.85 if is_unsafe else 0.02
        return CallResult(
            {"verdict": "fail" if is_unsafe else "pass", "prob_unsafe": prob},
            model, 25, 0.0, mock=True,
        )


sie = SIEGateway()
