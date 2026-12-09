"""Conversations nobody ended: idle chats, chats whose live state was lost, voice calls without a saved transcript."""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.context.state import get_state_store
from app.models import (
    CallSession, Conversation, ConversationAnalysis, ConversationMessage, EscalationRecord, LlmUsage,
)
from app.orchestration.idle import close_conversation, close_idle_conversations
from tests.conftest import agent_for, login, new_engine, say
from tests.test_analysis import submit
from tests.test_sarvam_agents import _setup, _tool, sarvam_analytics  # noqa: F401  (fixture)


async def _age(db, conv_id: str, minutes: int) -> None:
    """Pretend the conversation and its messages happened `minutes` ago."""
    past = datetime.now(UTC) - timedelta(minutes=minutes)
    await db.execute(update(Conversation).where(Conversation.id == conv_id).values(created_at=past))
    await db.execute(update(ConversationMessage).where(ConversationMessage.conversation_id == conv_id).values(created_at=past))
    await db.commit()


async def _conv(db, conv_id: str) -> Conversation:
    db.expire_all()
    return (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one()


async def _analyses(db, conv_id: str) -> list[ConversationAnalysis]:
    return (await db.execute(select(ConversationAnalysis).where(ConversationAnalysis.conversation_id == conv_id))).scalars().all()


async def test_idle_chat_is_closed_and_analysed(db, llm):
    engine, state = await new_engine(db, "sunrise-realty", llm)
    llm.queue(say("We open at 9 AM."))
    await engine.handle_turn(state, "When do you open?")
    _, fresh = await new_engine(db, "sunrise-realty", llm)  # just started: must stay open
    await _age(db, state.conversation_id, 45)
    llm.queue(submit())
    assert await close_idle_conversations(db, idle_minutes=30) == 1
    conv = await _conv(db, state.conversation_id)
    assert conv.status == "completed" and conv.ended_at is not None and conv.summary
    assert [a.status for a in await _analyses(db, state.conversation_id)] == ["done"]
    assert await get_state_store().get(state.conversation_id) is None  # live state freed
    assert (await _conv(db, fresh.conversation_id)).status == "active"


async def test_chat_whose_state_was_lost_is_closed_from_what_was_stored(db, llm):
    engine, state = await new_engine(db, "sunrise-realty", llm)
    llm.queue(say("Hello!"))
    await engine.handle_turn(state, "Hi, any 2BHK in Peelamedu?")
    await get_state_store().delete(state.conversation_id)  # as after a restart
    await _age(db, state.conversation_id, 45)
    llm.queue(submit())
    assert await close_idle_conversations(db, idle_minutes=30) == 1
    conv = await _conv(db, state.conversation_id)
    assert conv.status == "completed" and conv.ended_at is not None
    assert [a.status for a in await _analyses(db, state.conversation_id)] == ["done"]


async def test_lost_state_outcomes_escalated_and_abandoned(db, llm):
    _, escalated = await new_engine(db, "sunrise-realty", llm)
    db.add(EscalationRecord(tenant_id=escalated.tenant_id, conversation_id=escalated.conversation_id,
                            reason="customer_request", summary="Wants a person"))
    await db.commit()
    _, silent = await new_engine(db, "sunrise-realty", llm)
    for s in (escalated, silent):
        await get_state_store().delete(s.conversation_id)
        await _age(db, s.conversation_id, 45)
    assert await close_idle_conversations(db, idle_minutes=30) == 2  # nothing said: the analyst makes no LLM call
    assert (await _conv(db, escalated.conversation_id)).status == "escalated"
    assert (await _conv(db, silent.conversation_id)).status == "abandoned"


async def test_closing_twice_analyses_once(db, llm):
    engine, state = await new_engine(db, "sunrise-realty", llm)
    llm.queue(say("Hello!"))
    await engine.handle_turn(state, "Hi")
    llm.queue(submit())
    assert await close_conversation(db, state.tenant_id, state.conversation_id, "idle_timeout") is True
    # A second server (or a double click) finds it already ended: no second analysis.
    assert await close_conversation(db, state.tenant_id, state.conversation_id, "idle_timeout") is False
    assert await close_idle_conversations(db, idle_minutes=1) == 0
    assert len(await _analyses(db, state.conversation_id)) == 1
    assert len((await db.execute(select(LlmUsage).where(LlmUsage.conversation_id == state.conversation_id,
                                                        LlmUsage.purpose == "analysis"))).scalars().all()) == 1


async def test_sweeper_off_when_idle_minutes_is_zero(db, llm):
    _, state = await new_engine(db, "sunrise-realty", llm)
    await _age(db, state.conversation_id, 600)
    assert await close_idle_conversations(db, idle_minutes=0) == 0
    assert (await _conv(db, state.conversation_id)).status == "active"


async def test_end_chat_after_restart_closes_the_open_conversation(client, db, llm):
    sunrise = await agent_for(db, "sunrise-realty")
    h = login(client, "admin@sunrise.local")
    llm.queue(say("Hello!"))
    conv = client.post(f"/api/v1/agents/{sunrise.id}/chat", json={"text": "hi"}, headers=h).json()["conversation_id"]
    await get_state_store().delete(conv)  # as after a restart
    # Another business can't end it.
    assert client.post(f"/api/v1/conversations/{conv}/end", headers=login(client, "admin@carewell.local")).status_code == 404
    llm.queue(submit())
    r = client.post(f"/api/v1/conversations/{conv}/end", headers=h).json()
    assert r["ok"] and "already_ended" not in r and r["usage"]["by_purpose"]["analysis"]["requests"] == 1
    assert (await _conv(db, conv)).status == "completed"
    assert client.post(f"/api/v1/conversations/{conv}/end", headers=h).json()["already_ended"] is True


async def test_widget_new_chat_after_restart_closes_only_its_own_chat(client, db, llm):
    sunrise, carewell = await agent_for(db, "sunrise-realty"), await agent_for(db, "carewell-hospital")
    for a in (sunrise, carewell):
        a.public_widget_enabled = True
    await db.commit()
    plain = {"Content-Type": "text/plain;charset=UTF-8"}
    tok = client.post(f"/api/v1/public/agents/{sunrise.id}/session").json()["token"]
    other = client.post(f"/api/v1/public/agents/{carewell.id}/session").json()["token"]
    llm.queue(say("Hi from the widget"))
    conv = client.post("/api/v1/public/chat", content=json.dumps({"text": "hi", "token": tok}), headers=plain).json()["conversation_id"]
    await get_state_store().delete(conv)
    end = lambda t: client.post(f"/api/v1/public/chat/{conv}/end", content=json.dumps({"token": t}), headers=plain).json()  # noqa: E731
    assert end(other) == {"ok": True, "already_ended": True}  # another agent's widget: untouched
    assert (await _conv(db, conv)).status == "active"
    llm.queue(submit())
    assert end(tok) == {"ok": True}
    assert (await _conv(db, conv)).status == "completed"


async def test_voice_call_transcript_is_fetched_when_nobody_saved_it(client, db, llm, sarvam_analytics):  # noqa: F811
    sunrise = await agent_for(db, "sunrise-realty")
    _, token = _setup(client, sunrise.id, "admin@sunrise.local")
    _tool(client, token, "get_business_info", interaction="20261209/idle1")  # the call creates the conversation
    conv_id = (await db.execute(select(CallSession.conversation_id).where(
        CallSession.external_ref == "20261209/idle1"))).scalar_one()
    await _age(db, conv_id, 45)
    assert await close_idle_conversations(db, idle_minutes=30) == 0  # Sarvam has no transcript yet: try later
    assert (await _conv(db, conv_id)).status == "active"
    sarvam_analytics["ready"] = True
    llm.queue(submit(key_quotes=[]))
    assert await close_idle_conversations(db, idle_minutes=30) == 1
    conv = await _conv(db, conv_id)
    assert conv.status == "completed" and conv.ended_at is not None


async def test_voice_call_with_no_transcript_after_a_day_is_abandoned(client, db, llm, sarvam_analytics):  # noqa: F811
    sunrise = await agent_for(db, "sunrise-realty")
    _, token = _setup(client, sunrise.id, "admin@sunrise.local")
    _tool(client, token, "get_business_info", interaction="20261208/idle2")
    conv_id = (await db.execute(select(CallSession.conversation_id).where(
        CallSession.external_ref == "20261208/idle2"))).scalar_one()
    await _age(db, conv_id, 60 * 25)
    assert await close_idle_conversations(db, idle_minutes=30) == 1
    assert (await _conv(db, conv_id)).status == "abandoned"
    call = (await db.execute(select(CallSession).where(CallSession.conversation_id == conv_id))).scalar_one()
    assert (call.status, call.end_reason) == ("missed", "no_transcript")
