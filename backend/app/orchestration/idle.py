"""Close conversations nobody ended: idle chats, chats whose live state was lost, voice calls with no saved transcript.

A chat normally ends when someone clicks End chat / New chat. A website visitor who just closes the tab, or a backend
restart (the in-process state store is lost), would leave it ``active`` forever: never analysed, never summarised,
counted as active on the dashboard, and (in memory) never freed. The sweeper closes them after
``CONVERSATION_IDLE_MINUTES`` without a new message, then the post-call analyst runs as usual.

Voice calls (``sarvam_voice``) are created by the first tool call and finished when their transcript is saved. If the
browser never asked for it, the sweeper fetches it from Sarvam. If Sarvam still has none a day later, nothing was
recorded and the call is closed as abandoned.
"""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.agent import analyse_conversation
from app.context.state import get_state_store
from app.core.logging import log
from app.core.timeutil import as_utc
from app.models import (
    AnalyticsEvent, CallSession, Conversation, ConversationMessage, EscalationRecord, SarvamAgentLink,
)

# Closed from the conversation state or the stored messages. web_voice is the removed in-house voice pipeline: its
# leftover open calls can never end any other way.
TEXT_CHANNELS = ("web_text", "widget", "web_voice")
VOICE_CHANNEL = "sarvam_voice"
VOICE_GIVE_UP = timedelta(hours=24)  # Sarvam has no transcript this long after the call: nothing was recorded


async def claim(db: AsyncSession, tenant_id: str, conversation_id: str) -> bool:
    """Mark an active conversation ended, atomically. True only for the one caller that wins, so two servers (or a
    double click) can't end and analyse the same conversation twice."""
    res = await db.execute(update(Conversation).where(
        Conversation.tenant_id == tenant_id, Conversation.id == conversation_id,
        Conversation.status == "active", Conversation.ended_at.is_(None)).values(ended_at=datetime.now(UTC)))
    return res.rowcount == 1


async def close_conversation(db: AsyncSession, tenant_id: str, conversation_id: str, reason: str) -> bool:
    """End an active text conversation, with or without its live state. Returns False if it was already ended.

    With live state this is the normal end (``end_conversation``). Without it (lost on restart or expired in Redis)
    the outcome is rebuilt from what was stored: the caller's messages and any escalation.
    """
    from app.orchestration.lifecycle import end_conversation

    state = await get_state_store().get(conversation_id)
    if state and state.tenant_id == tenant_id:
        return await end_conversation(db, state, reason)
    if not await claim(db, tenant_id, conversation_id):
        await db.rollback()
        return False
    conv = (await db.execute(select(Conversation).where(
        Conversation.tenant_id == tenant_id, Conversation.id == conversation_id))).scalar_one()
    user_turns = (await db.execute(select(func.count()).where(
        ConversationMessage.tenant_id == tenant_id, ConversationMessage.conversation_id == conversation_id,
        ConversationMessage.role == "user"))).scalar() or 0
    escalated = (await db.execute(select(exists().where(
        EscalationRecord.tenant_id == tenant_id, EscalationRecord.conversation_id == conversation_id)))).scalar()
    if escalated:
        conv.status, conv.resolved = "escalated", False
    elif not user_turns:
        conv.status = "abandoned"
    else:
        conv.status = "completed"  # `resolved` stays unknown here; the analyst records it
    db.add(AnalyticsEvent(tenant_id=tenant_id, agent_id=conv.agent_id, conversation_id=conversation_id,
                          name="conversation_ended", properties={"status": conv.status, "reason": reason,
                                                                 "language": conv.language}))
    await db.commit()
    await analyse_conversation(db, tenant_id, conversation_id)
    return True


async def _close_voice(db: AsyncSession, tenant_id: str, conversation_id: str, created_at: datetime) -> bool:
    """Save a voice call's transcript from Sarvam; after VOICE_GIVE_UP with none, close it as abandoned."""
    from app.api.sarvam_agents import save_transcript

    conv = (await db.execute(select(Conversation).where(
        Conversation.tenant_id == tenant_id, Conversation.id == conversation_id))).scalar_one()
    call = (await db.execute(select(CallSession).where(
        CallSession.tenant_id == tenant_id, CallSession.conversation_id == conversation_id))).scalars().first()
    link = (await db.execute(select(SarvamAgentLink).where(
        SarvamAgentLink.tenant_id == tenant_id, SarvamAgentLink.agent_id == conv.agent_id))).scalar_one_or_none()
    if call and call.external_ref and link:
        try:
            r = await save_transcript(db, link, call.external_ref)
            if not r["pending"]:
                return True
        except HTTPException as e:  # not configured, Sarvam unreachable or rate limiting: try again next sweep
            await db.rollback()
            log.info("idle_voice_transcript_unavailable", conversation_id=conversation_id, status=e.status_code)
    if datetime.now(UTC) - created_at < VOICE_GIVE_UP:
        return False
    if not await claim(db, tenant_id, conversation_id):
        await db.rollback()
        return False
    conv = (await db.execute(select(Conversation).where(
        Conversation.tenant_id == tenant_id, Conversation.id == conversation_id))).scalar_one()
    conv.status = "abandoned"
    if call:
        call = await db.get(CallSession, call.id)
        call.status, call.ended_at = "missed", call.ended_at or datetime.now(UTC)
        call.end_reason = call.end_reason or "no_transcript"
    db.add(AnalyticsEvent(tenant_id=tenant_id, agent_id=conv.agent_id, conversation_id=conversation_id,
                          name="conversation_ended", properties={"status": "abandoned", "reason": "no_transcript"}))
    await db.commit()
    return True


async def close_idle_conversations(db: AsyncSession, idle_minutes: int, limit: int = 20) -> int:
    """Close up to ``limit`` conversations with no message for ``idle_minutes``, oldest first. Returns how many.

    Each one is handled on its own, by plain ids: a failure (or the analyst's rollback) never stops the others.
    """
    if idle_minutes <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(minutes=idle_minutes)
    last = (select(ConversationMessage.conversation_id, func.max(ConversationMessage.created_at).label("at"))
            .group_by(ConversationMessage.conversation_id).subquery())
    rows = (await db.execute(
        select(Conversation.id, Conversation.tenant_id, Conversation.channel, Conversation.created_at)
        .outerjoin(last, last.c.conversation_id == Conversation.id)
        .where(Conversation.status == "active", Conversation.ended_at.is_(None),
               Conversation.channel.in_((*TEXT_CHANNELS, VOICE_CHANNEL)),
               func.coalesce(last.c.at, Conversation.created_at) < cutoff)
        .order_by(Conversation.created_at).limit(limit))).all()
    closed = 0
    for conv_id, tenant_id, channel, created_at in rows:
        try:
            if channel == VOICE_CHANNEL:
                done = await _close_voice(db, tenant_id, conv_id, as_utc(created_at))
            else:
                done = await close_conversation(db, tenant_id, conv_id, "idle_timeout")
            closed += int(done)
        except Exception as e:  # never let one conversation stop the sweep
            await db.rollback()
            log.warning("idle_close_failed", conversation_id=conv_id, error=type(e).__name__)
    if closed:
        log.info("idle_conversations_closed", count=closed)
    return closed
