"""Token usage per conversation: record each LLM request's reported tokens, and total them for a call."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.base import LLMResponse
from app.models import LlmUsage

TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens", "reasoning_tokens", "cached_tokens")


def model_name(llm, resp: LLMResponse | None) -> str:
    """The model the provider said it used, else the configured one, else the provider's class (test doubles)."""
    if resp is not None and resp.model:
        return resp.model
    from app.core.config import get_settings
    from app.llm.sarvam import SarvamLLM

    return get_settings().sarvam_llm_model if isinstance(llm, SarvamLLM) else type(llm).__name__


def usage_rows(responses: list[tuple[str, LLMResponse]], *, tenant_id: str, conversation_id: str,
               agent_id: str | None, llm) -> list[LlmUsage]:
    """One row per LLM response, (purpose, response) pairs in order. Rows are returned, not added: callers add them
    right before their final commit, so a tool's rollback earlier in the turn can't discard them."""
    rows = []
    for purpose, resp in responses:
        u = resp.usage or {}
        rows.append(LlmUsage(tenant_id=tenant_id, conversation_id=conversation_id, agent_id=agent_id, purpose=purpose,
                             model=model_name(llm, resp), **{f: u.get(f) for f in TOKEN_FIELDS}))
    return rows


async def conversation_usage(db: AsyncSession, tenant_id: str, conversation_id: str) -> dict:
    """Totals for one conversation, overall and per purpose (reply, analysis).

    ``requests`` counts LLM requests; ``unreported`` counts those whose provider gave no token numbers, so a total
    of 0 is never shown for usage that simply wasn't reported.
    """
    sums = [func.sum(getattr(LlmUsage, f)) for f in TOKEN_FIELDS]
    rows = (await db.execute(
        select(LlmUsage.purpose, func.count(), func.count(LlmUsage.total_tokens), *sums)
        .where(LlmUsage.tenant_id == tenant_id, LlmUsage.conversation_id == conversation_id)
        .group_by(LlmUsage.purpose))).all()
    models = (await db.execute(select(LlmUsage.model).distinct().where(
        LlmUsage.tenant_id == tenant_id, LlmUsage.conversation_id == conversation_id))).scalars().all()

    def block(requests: int, reported: int, values) -> dict:
        return {"requests": requests, "unreported": requests - reported,
                **{f: int(v) if v is not None else None for f, v in zip(TOKEN_FIELDS, values, strict=True)}}

    by_purpose = {r[0]: block(r[1], r[2], r[3:]) for r in rows}
    totals = [sum((b[f] or 0) for b in by_purpose.values()) if any(b[f] is not None for b in by_purpose.values())
              else None for f in TOKEN_FIELDS]
    return {**block(sum(b["requests"] for b in by_purpose.values()),
                    sum(b["requests"] - b["unreported"] for b in by_purpose.values()), totals),
            "by_purpose": by_purpose, "models": sorted(m for m in models if m)}


async def total_tokens_by_conversation(db: AsyncSession, tenant_id: str, conversation_ids: list[str]) -> dict[str, int]:
    """{conversation_id: total tokens} for the Calls list (only conversations with reported usage)."""
    if not conversation_ids:
        return {}
    rows = (await db.execute(
        select(LlmUsage.conversation_id, func.sum(LlmUsage.total_tokens))
        .where(LlmUsage.tenant_id == tenant_id, LlmUsage.conversation_id.in_(conversation_ids),
               LlmUsage.total_tokens.is_not(None))
        .group_by(LlmUsage.conversation_id))).all()
    return {cid: int(total) for cid, total in rows}
