"""Token usage per call: parsing Sarvam's usage, recording each LLM request, and showing totals when a call ends."""

import json

from sqlalchemy import select

from app.llm.base import LLMResponse, ToolCall, normalize_usage
from app.llm.sarvam import SarvamLLM
from app.models import LlmUsage
from app.tools.registry import _REGISTRY, ToolSpec
from tests.conftest import agent_for, login, new_engine
from tests.test_analysis import GOOD, SUBMIT

SARVAM_USAGE = {"completion_tokens": 2, "prompt_tokens": 20, "total_tokens": 22,
                "completion_tokens_details": {"reasoning_tokens": 0, "audio_tokens": None},
                "prompt_tokens_details": {"cached_tokens": 5}}


def say_u(text: str, prompt: int, completion: int) -> LLMResponse:
    return LLMResponse(content=text, usage=normalize_usage(
        {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}))


def call_u(tool: str, prompt: int, completion: int, **args) -> LLMResponse:
    r = say_u("", prompt, completion)
    r.tool_calls = [ToolCall(id=f"c_{tool}", name=tool, arguments=json.dumps(args))]
    return r


def submit_u(prompt: int, completion: int, **overrides) -> LLMResponse:
    r = say_u("", prompt, completion)
    r.tool_calls = [ToolCall(id="c_submit", name=SUBMIT, arguments=json.dumps({**GOOD, **overrides}))]
    return r


# ---- parsing ---------------------------------------------------------------------------------------------------------

def test_normalize_sarvam_usage():
    assert normalize_usage(SARVAM_USAGE) == {"prompt_tokens": 20, "completion_tokens": 2, "total_tokens": 22,
                                             "reasoning_tokens": 0, "cached_tokens": 5}


def test_normalize_fills_total_and_rejects_junk():
    assert normalize_usage({"prompt_tokens": 7, "completion_tokens": 3})["total_tokens"] == 10
    assert normalize_usage(None) is None and normalize_usage({}) is None and normalize_usage("x") is None
    assert normalize_usage({"prompt_tokens": True, "completion_tokens": -1}) is None  # not real counts


async def test_sarvam_provider_reads_usage_and_model():
    class FakeClient:
        async def chat(self, messages, **kw):
            return {"model": "sarvam-105b-conversations", "usage": SARVAM_USAGE,
                    "choices": [{"message": {"role": "assistant", "content": "Hi"}}]}

    resp = await SarvamLLM(client=FakeClient()).complete([{"role": "user", "content": "hi"}])
    assert resp.content == "Hi" and resp.usage["total_tokens"] == 22 and resp.model == "sarvam-105b-conversations"


# ---- recording and totals ------------------------------------------------------------------------------------------

async def test_ending_a_chat_returns_its_token_usage(client, db, llm):
    sunrise = await agent_for(db, "sunrise-realty")
    h = login(client, "admin@sunrise.local")
    # Turn 1: a tool round, then the reply (2 requests). Turn 2: one reply. Then the analyst (1 request).
    llm.queue(call_u("get_business_info", 100, 10), say_u("We open at 9 AM.", 150, 20), say_u("You're welcome!", 200, 5),
              submit_u(300, 60))
    r = client.post(f"/api/v1/agents/{sunrise.id}/chat", json={"text": "When do you open?"}, headers=h)
    conv = r.json()["conversation_id"]
    client.post(f"/api/v1/agents/{sunrise.id}/chat", json={"text": "Thanks", "conversation_id": conv}, headers=h)
    end = client.post(f"/api/v1/conversations/{conv}/end", headers=h).json()
    u = end["usage"]
    assert (u["requests"], u["unreported"]) == (4, 0)
    assert (u["prompt_tokens"], u["completion_tokens"], u["total_tokens"]) == (750, 95, 845)
    assert u["by_purpose"]["reply"]["requests"] == 3 and u["by_purpose"]["reply"]["total_tokens"] == 485
    assert u["by_purpose"]["analysis"]["requests"] == 1 and u["by_purpose"]["analysis"]["total_tokens"] == 360
    assert u["models"] == ["ScriptedLLM"]
    # The same totals on the call page and in the Calls list.
    assert client.get(f"/api/v1/conversations/{conv}", headers=h).json()["usage"] == u
    rows = client.get("/api/v1/conversations", headers=h).json()
    assert next(c for c in rows if c["id"] == conv)["total_tokens"] == 845
    # Ending again doesn't re-run anything and reports the same usage.
    again = client.post(f"/api/v1/conversations/{conv}/end", headers=h).json()
    assert again["already_ended"] and again["usage"]["total_tokens"] == 845


async def test_unreported_usage_is_counted_but_not_shown_as_zero(client, db, llm):
    from tests.conftest import say
    from tests.test_analysis import submit

    sunrise = await agent_for(db, "sunrise-realty")
    h = login(client, "admin@sunrise.local")
    llm.queue(say("Hello!"), submit())  # the test double reports no usage
    conv = client.post(f"/api/v1/agents/{sunrise.id}/chat", json={"text": "hi"}, headers=h).json()["conversation_id"]
    u = client.post(f"/api/v1/conversations/{conv}/end", headers=h).json()["usage"]
    assert (u["requests"], u["unreported"], u["total_tokens"]) == (2, 2, None)
    assert next(c for c in client.get("/api/v1/conversations", headers=h).json() if c["id"] == conv)["total_tokens"] is None


async def test_usage_survives_a_tool_failure_rollback(db, llm):
    spec = _REGISTRY["search_properties"]

    async def broken(ctx, args):
        raise ConnectionError("db down")

    _REGISTRY["search_properties"] = ToolSpec(spec.name, spec.description, spec.params, broken, spec.industry)
    try:
        engine, state = await new_engine(db, "sunrise-realty", llm)
        llm.queue(call_u("search_properties", 120, 15, city="Coimbatore"), say_u("Sorry, our system is down.", 140, 12))
        await engine.handle_turn(state, "2BHK in Coimbatore", "en-IN")
    finally:
        _REGISTRY["search_properties"] = spec
    rows = (await db.execute(select(LlmUsage).where(LlmUsage.conversation_id == state.conversation_id))).scalars().all()
    assert sorted(r.total_tokens for r in rows) == [135, 152] and {r.purpose for r in rows} == {"reply"}
    assert all(r.tenant_id == state.tenant_id for r in rows)


async def test_guardrail_turns_use_no_tokens(db, llm):
    engine, state = await new_engine(db, "carewell-hospital", llm)
    await engine.handle_turn(state, "My father has chest pain", "en-IN")  # emergency guard, no LLM call
    assert (await db.execute(select(LlmUsage))).scalars().all() == []


async def test_failed_analysis_attempts_still_count(db, llm):
    from app.orchestration.lifecycle import end_conversation

    engine, state = await new_engine(db, "sunrise-realty", llm)
    llm.queue(say_u("Hi there.", 50, 5), say_u("no tool call", 80, 4), say_u("still none", 90, 4), say_u("nope", 95, 3))
    await engine.handle_turn(state, "hello")
    await end_conversation(db, state)
    rows = (await db.execute(select(LlmUsage).where(LlmUsage.purpose == "analysis"))).scalars().all()
    assert len(rows) == 3 and sum(r.total_tokens for r in rows) == 84 + 94 + 98


async def test_usage_is_tenant_isolated(client, db, llm):
    sunrise = await agent_for(db, "sunrise-realty")
    h = login(client, "admin@sunrise.local")
    llm.queue(say_u("Hello!", 40, 5), submit_u(60, 10))
    conv = client.post(f"/api/v1/agents/{sunrise.id}/chat", json={"text": "hi"}, headers=h).json()["conversation_id"]
    client.post(f"/api/v1/conversations/{conv}/end", headers=h)
    other = login(client, "admin@carewell.local")
    assert client.get(f"/api/v1/conversations/{conv}", headers=other).status_code == 404
    assert client.post(f"/api/v1/conversations/{conv}/end", headers=other).status_code == 404
    assert all(c["id"] != conv for c in client.get("/api/v1/conversations", headers=other).json())


async def test_voice_call_reports_only_the_analysis(client, db, llm, sarvam_analytics):  # noqa: F811
    from tests.test_sarvam_agents import _setup

    llm.queue(submit_u(400, 70, key_quotes=[]))
    sunrise = await agent_for(db, "sunrise-realty")
    h, _ = _setup(client, sunrise.id, "admin@sunrise.local")
    sarvam_analytics["ready"] = True
    r = client.post(f"/api/v1/agents/{sunrise.id}/sarvam/calls", json={"interaction_id": "20261120/abc123"}, headers=h).json()
    assert r["usage"]["total_tokens"] == 470 and list(r["usage"]["by_purpose"]) == ["analysis"]


from tests.test_sarvam_agents import sarvam_analytics  # noqa: E402,F401  (fixture)
