"""IndicBERT sentiment: aggregation maths, its place in the analyst (with LLM fallback), and the real exported model."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.analysis.sentiment import (
    MODEL_NAME, CallSentiment, IndicBertSentiment, SentimentUnavailable, aggregate, calibrate, set_sentiment_model,
)
from app.models import ConversationAnalysis
from app.orchestration.lifecycle import end_conversation
from tests.conftest import login, new_engine, say
from tests.test_analysis import submit

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "indicbert-sentiment"


# ---- aggregation ---------------------------------------------------------------------------------------------------

def test_calibration_keeps_only_confident_scores():
    assert calibrate(0.99) == pytest.approx(0.9) and calibrate(-0.99) == pytest.approx(-0.9)
    # Real model scores for plain requests (ICU hours +0.85, Tamil appointment -0.75, price question -0.54) are noise.
    assert calibrate(0.85) == calibrate(-0.75) == calibrate(-0.54) == 0


def test_clear_positive_and_negative():
    assert aggregate(["Thank you so much, that was really helpful"], [0.99]).label == "positive"
    assert aggregate(["This is the worst service I have ever had"], [-0.99]).label == "negative"


def test_unconfident_scores_are_neutral():
    s = aggregate(["What is the price of a 3BHK?", "Can you tell me the ICU visiting hours?"], [-0.54, 0.85])
    assert (s.label, s.score, s.trend) == ("neutral", 0.0, "steady")
    assert s.message_scores == [-0.54, 0.85]  # raw scores are kept for inspection


def test_strongly_both_ways_is_mixed():
    s = aggregate(["Your sales team never turned up, I am angry", "But thank you, the price is really good"], [-0.99, 0.99])
    assert s.label == "mixed"


def test_short_replies_weigh_little():
    # A long angry message outweighs a bare "ok" that the classifier rated confidently positive.
    s = aggregate(["Nobody called me back for three days, this is unacceptable", "ok"], [-0.99, 0.99])
    assert s.label == "negative" and s.score < -0.2


def test_later_messages_weigh_more_and_set_the_trend():
    texts = ["I am really upset that nobody came for the visit", "Okay, I understand now",
             "Thank you, that is very helpful, I am happy now"]
    s = aggregate(texts, [-0.99, 0.5, 0.99])
    assert s.trend == "improving" and s.score > 0
    assert aggregate(list(reversed(texts)), [0.99, 0.5, -0.99]).trend == "worsening"


def test_empty_messages_are_ignored():
    assert aggregate(["", "   "], [0.9, -0.9]) == CallSentiment("neutral", 0.0, "steady", [])


def test_missing_model_files_say_how_to_fix(tmp_path):
    with pytest.raises(SentimentUnavailable, match="export_sentiment_onnx"):
        IndicBertSentiment(tmp_path).load()


# ---- in the analyst ------------------------------------------------------------------------------------------------

class FakeModel:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.seen = result, error, None

    async def analyse(self, texts):
        self.seen = texts
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def local_model():
    yield lambda m: set_sentiment_model(m)
    set_sentiment_model(None)


async def _ended(db, llm, caller="I booked a visit and nobody came. Really disappointed."):
    engine, state = await new_engine(db, "sunrise-realty", llm)
    llm.script.insert(0, say("I'm sorry to hear that."))
    await engine.handle_turn(state, caller)
    await end_conversation(db, state)
    db.expire_all()
    return state, (await db.execute(select(ConversationAnalysis).where(
        ConversationAnalysis.conversation_id == state.conversation_id))).scalar_one()


async def test_indicbert_owns_sentiment_and_llm_the_rest(db, llm, local_model):
    fake = FakeModel(CallSentiment("negative", -0.72, "worsening", [-0.72]))
    local_model(fake)
    llm.queue(submit(sentiment="positive", sentiment_score=0.5))  # the LLM disagrees
    state, a = await _ended(db, llm)
    assert fake.seen == ["I booked a visit and nobody came. Really disappointed."]  # caller's words only
    assert (a.status, a.sentiment, a.sentiment_score, a.sentiment_trend) == ("done", "negative", -0.72, "worsening")
    assert a.sentiment_source == MODEL_NAME and a.summary  # summary etc. still from the LLM
    assert any("IndicBERT rated the caller negative; the LLM had said positive" in c for c in a.checks)


async def test_falls_back_to_llm_when_indicbert_cannot_run(db, llm, local_model):
    local_model(FakeModel(error=SentimentUnavailable("Run: uv sync --extra sentiment")))
    llm.queue(submit())
    state, a = await _ended(db, llm)
    assert a.status == "done" and a.sentiment == "positive" and a.sentiment_source == "ScriptedLLM"
    assert any("IndicBERT couldn't run" in c and "uv sync --extra sentiment" in c for c in a.checks)


async def test_unexpected_model_error_also_falls_back(db, llm, local_model):
    local_model(FakeModel(error=RuntimeError("onnx exploded")))
    llm.queue(submit())
    state, a = await _ended(db, llm)
    assert a.status == "done" and a.sentiment_source == "ScriptedLLM"


async def test_sentiment_kept_when_the_llm_step_fails(db, llm, local_model):
    local_model(FakeModel(CallSentiment("negative", -0.6, "steady", [-0.6])))
    llm.queue(RuntimeError("model down"))
    state, a = await _ended(db, llm)
    assert a.status == "failed" and (a.sentiment, a.sentiment_source) == ("negative", MODEL_NAME)


async def test_api_reports_the_sentiment_source(db, llm, local_model, client):
    local_model(FakeModel(CallSentiment("negative", -0.5, "steady", [-0.5])))
    llm.queue(submit())
    state, _ = await _ended(db, llm)
    h = login(client, "admin@sunrise.local")
    a = client.get(f"/api/v1/conversations/{state.conversation_id}", headers=h).json()["analysis"]
    assert (a["sentiment"], a["sentiment_source"]) == ("negative", MODEL_NAME)


# ---- the real exported model (skipped unless it's installed and exported) -----------------------------------------

def _real_model_ready() -> bool:
    try:
        import onnxruntime  # noqa: F401
        import tokenizers  # noqa: F401
    except ImportError:
        return False
    return (MODEL_DIR / "model.onnx").exists() and (MODEL_DIR / "meta.json").exists()


real = pytest.mark.skipif(not _real_model_ready(), reason="IndicBERT ONNX export or `--extra sentiment` not installed")


@real
def test_onnx_pipeline_matches_pytorch_reference():
    """Our tokenizers + onnxruntime pipeline must reproduce the probabilities PyTorch gave at export time."""
    meta = json.loads((MODEL_DIR / "meta.json").read_text(encoding="utf-8"))
    probe = meta["probe"]
    fp32 = IndicBertSentiment(MODEL_DIR, quantized=False)
    scores = fp32.score_texts(list(probe))
    pos = meta["positive_index"]
    for (text, ref), score in zip(probe.items(), scores, strict=True):
        assert abs(score - (2 * ref[pos] - 1)) < 2e-3, text


@real
def test_real_model_reads_clear_sentiment_in_four_languages():
    model = IndicBertSentiment(MODEL_DIR, quantized=True)
    pos = ["Thank you so much, this was really helpful and I am very happy with the service.",
           "மிக்க நன்றி, உங்கள் சேவை மிகவும் அருமையாக இருந்தது.", "बहुत धन्यवाद, आपकी सेवा बहुत अच्छी थी।"]
    neg = ["This is terrible. Nobody turned up for my visit and I am really angry.",
           "இது மிகவும் மோசமான சேவை, எனக்கு கோபமாக இருக்கிறது.", "यह बहुत खराब सेवा है, मैं बहुत नाराज़ हूँ।"]
    assert all(s > 0.9 for s in model.score_texts(pos))
    assert all(s < -0.9 for s in model.score_texts(neg))


@real
async def test_real_model_whole_calls():
    model = IndicBertSentiment(MODEL_DIR, quantized=True)
    requests_only = ["What is the price of a 3BHK in Peelamedu?", "Can you tell me the visiting hours for the ICU?",
                     "எனக்கு நாளை காலை டாக்டர் அப்பாயின்ட்மென்ட் வேண்டும்"]
    assert (await model.analyse(requests_only)).label == "neutral"
    annoyed = ["I booked a site visit last week and nobody turned up. I'm really annoyed.",
               "What is the price of a 3BHK in Peelamedu?",
               "Okay, thanks for the price. But please make sure someone from sales calls me back about the missed visit."]
    assert (await model.analyse(annoyed)).label == "negative"
