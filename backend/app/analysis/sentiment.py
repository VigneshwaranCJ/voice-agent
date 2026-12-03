"""Caller sentiment from ai4bharat/IndicBERTv2-alpha-SentimentClassification, run locally with ONNX Runtime.

The model is a binary (negative / positive) classifier for one text at a time, trained on product reviews. A call is
many short caller messages, so:

* each caller message gets a score  p(positive) - p(negative)  in [-1, 1], and only confident ones count (see
  ``CONFIDENT``): the model has no neutral class, so ordinary requests would otherwise read as sentiment;
* the call's score is a weighted mean: longer messages count more (a bare "ok" says little) and later messages count
  more (how the call ended matters most);
* the label is positive / negative past a margin, ``mixed`` when the caller was clearly both, else ``neutral``;
* the trend compares the first half of the call with the second.

Optional: needs ``uv sync --extra sentiment`` and a model exported by ``scripts/export_sentiment_onnx.py``. If either
is missing, ``SentimentUnavailable`` says exactly what to do and the analyst falls back to the LLM's judgement.
"""

import asyncio
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import get_settings
from app.core.logging import log

MODEL_NAME = "IndicBERTv2-alpha-SentimentClassification"
BATCH = 16
# The model has no neutral class and was trained on product reviews: plain requests ("What is the price?", "visiting
# hours?", a Tamil appointment request) land anywhere from -0.75 to +0.85, while clear sentiment in English, Tamil and
# Hindi scores about ±0.99. So only messages it is at least 95% sure about (|score| >= 0.9) count; the rest are
# neutral. Measured on the probe sentences in models/indicbert-sentiment/meta.json; revisit with real transcripts.
CONFIDENT = 0.9
POSITIVE_AT, NEGATIVE_AT = 0.2, -0.2  # call-level label margins (on the calibrated scale)
STRONG = 0.5  # a calibrated message score this far from 0 is clearly positive/negative (for "mixed")
MIXED_UNLESS = 0.5  # clearly both ways is "mixed" unless the weighted score leans this far to one side
TREND_DELTA = 0.3


class SentimentUnavailable(RuntimeError):
    """The local sentiment model can't run here; the message says how to fix it."""


@dataclass
class CallSentiment:
    label: str  # positive | neutral | negative | mixed
    score: float  # -1 .. 1
    trend: str  # improving | steady | worsening
    message_scores: list[float] = field(default_factory=list)
    model: str = MODEL_NAME


def _words(text: str) -> int:
    return len(text.split())


def calibrate(score: float) -> float:
    """Raw score -> -1..1 where anything the model isn't confident about is 0 (see CONFIDENT)."""
    strength = max(0.0, (abs(score) - CONFIDENT) / (1 - CONFIDENT))
    return min(1.0, strength) * (1 if score > 0 else -1)


def aggregate(texts: list[str], scores: list[float]) -> CallSentiment:
    """Combine raw per-message scores (same order as the caller's messages) into the call's sentiment."""
    pairs = [(t, calibrate(s)) for t, s in zip(texts, scores, strict=True) if _words(t)]
    raw = [round(s, 3) for t, s in zip(texts, scores, strict=True) if _words(t)]
    if not pairs:
        return CallSentiment("neutral", 0.0, "steady", [])
    n = len(pairs)
    weights = []
    for i, (t, _) in enumerate(pairs):
        length = min(1.0, _words(t) / 6)  # a 1-word "ok" weighs 1/6 of a full sentence
        recency = 0.75 + (i / (n - 1) * 0.5 if n > 1 else 0.5)  # first message 0.75x, last 1.25x
        weights.append(length * recency)
    vals = [s for _, s in pairs]
    score = sum(w * s for w, s in zip(weights, vals, strict=True)) / sum(weights)
    substantial = [s for (t, s) in pairs if _words(t) >= 3]
    clearly_pos = any(s >= STRONG for s in substantial)
    clearly_neg = any(s <= -STRONG for s in substantial)
    if clearly_pos and clearly_neg and abs(score) < MIXED_UNLESS:
        label = "mixed"
    elif score >= POSITIVE_AT:
        label = "positive"
    elif score <= NEGATIVE_AT:
        label = "negative"
    else:
        label = "neutral"
    trend = "steady"
    if n >= 2:
        half = n // 2
        first, second = vals[:half] or vals[:1], vals[half:]
        delta = sum(second) / len(second) - sum(first) / len(first)
        trend = "improving" if delta >= TREND_DELTA else "worsening" if delta <= -TREND_DELTA else "steady"
    return CallSentiment(label, round(max(-1.0, min(1.0, score)), 3), trend, raw)


class IndicBertSentiment:
    """ONNX Runtime + tokenizers. Loaded once per process; thread-safe to run."""

    def __init__(self, model_dir: str | Path, quantized: bool = True):
        self.dir = Path(model_dir)
        self.quantized = quantized
        self._session = None
        self._tok = None
        self._positive = 1
        self._lock = threading.Lock()

    def load(self) -> None:
        if self._session is not None:
            return
        with self._lock:
            if self._session is not None:
                return
            try:
                import numpy  # noqa: F401
                import onnxruntime as ort
                from tokenizers import Tokenizer
            except ImportError as e:
                raise SentimentUnavailable(
                    f"IndicBERT sentiment needs extra packages ({e.name}). Run: uv sync --extra sentiment") from None
            onnx = self.dir / ("model.int8.onnx" if self.quantized else "model.onnx")
            meta_file = self.dir / "meta.json"
            if not onnx.exists() or not meta_file.exists() or not (self.dir / "tokenizer.json").exists():
                raise SentimentUnavailable(
                    f"IndicBERT model not found in {self.dir}. Export it with scripts/export_sentiment_onnx.py "
                    "(see docs/setup/SENTIMENT.md).")
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            tok = Tokenizer.from_file(str(self.dir / "tokenizer.json"))
            tok.enable_truncation(max_length=int(meta.get("max_length", 512)))
            tok.enable_padding(pad_id=tok.token_to_id("<pad>"), pad_token="<pad>")
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            self._session = ort.InferenceSession(str(onnx), sess_options=opts, providers=["CPUExecutionProvider"])
            self._tok, self._positive = tok, int(meta["positive_index"])
            log.info("sentiment_model_loaded", model=MODEL_NAME, file=onnx.name, revision=meta.get("revision"))

    def score_texts(self, texts: list[str]) -> list[float]:
        """p(positive) - p(negative) for each text, in [-1, 1]."""
        import numpy as np

        self.load()
        out: list[float] = []
        for i in range(0, len(texts), BATCH):
            enc = self._tok.encode_batch([" ".join(t.split()) or "." for t in texts[i:i + BATCH]])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            logits = self._session.run(["logits"], {"input_ids": ids, "attention_mask": mask})[0]
            e = np.exp(logits - logits.max(axis=1, keepdims=True))
            probs = e / e.sum(axis=1, keepdims=True)
            pos = probs[:, self._positive]
            out.extend(float(2 * p - 1) for p in pos)  # p_pos - p_neg with two classes
        return out

    async def analyse(self, caller_texts: list[str]) -> CallSentiment:
        scores = await asyncio.to_thread(self.score_texts, caller_texts)
        return aggregate(caller_texts, scores)


_model: "IndicBertSentiment | None" = None
_override = None


def get_sentiment_model():
    """The configured local sentiment model, or None when SENTIMENT_PROVIDER isn't ``indicbert``."""
    if _override is not None:
        return _override
    s = get_settings()
    if s.sentiment_provider != "indicbert":
        return None
    global _model
    if _model is None:
        _model = IndicBertSentiment(s.sentiment_model_dir, quantized=s.sentiment_quantized)
    return _model


def set_sentiment_model(model) -> None:
    """Swap the scorer (tests). None restores the configured one."""
    global _override
    _override = model


async def warm_up() -> None:
    """Load the model in the background at startup so the first call doesn't wait for it."""
    model = get_sentiment_model()
    if not model:
        return
    try:
        await asyncio.to_thread(model.load)
    except SentimentUnavailable as e:
        log.warning("sentiment_model_unavailable", hint=str(e))
    except Exception as e:  # never stop the server over an optional model
        log.warning("sentiment_model_failed", error=f"{type(e).__name__}: {e}")
