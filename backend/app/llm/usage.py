"""Token usage per conversation: record each LLM request's reported tokens, and total them for a call or a period."""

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


def pricing() -> dict | None:
    """The configured LLM prices in rupees per million tokens, or None when they aren't both set."""
    from app.core.config import get_settings

    s = get_settings()
    if s.llm_price_input_inr_per_million is None or s.llm_price_output_inr_per_million is None:
        return None
    return {"currency": "INR", "input_per_million": s.llm_price_input_inr_per_million,
            "output_per_million": s.llm_price_output_inr_per_million}


def cost_inr(prompt_tokens: int | None, completion_tokens: int | None) -> float | None:
    """Rupee cost of reported tokens at the configured prices. None when prices aren't configured or no counts
    were reported: an unknown cost is never shown as 0."""
    p = pricing()
    if p is None or prompt_tokens is None or completion_tokens is None:
        return None
    return round((prompt_tokens * p["input_per_million"] + completion_tokens * p["output_per_million"]) / 1_000_000, 4)


async def _summary(db: AsyncSession, tenant_id: str, *where) -> dict:
    """Totals over the tenant's usage rows matching ``where``, overall and per purpose (reply, analysis).

    ``requests`` counts LLM requests; ``unreported`` counts those whose provider gave no token numbers, so a total
    of 0 is never shown for usage that simply wasn't reported.
    """
    scope = (LlmUsage.tenant_id == tenant_id, *where)
    sums = [func.sum(getattr(LlmUsage, f)) for f in TOKEN_FIELDS]
    rows = (await db.execute(
        select(LlmUsage.purpose, func.count(), func.count(LlmUsage.total_tokens), *sums)
        .where(*scope).group_by(LlmUsage.purpose))).all()
    models = (await db.execute(select(LlmUsage.model).distinct().where(*scope))).scalars().all()

    def block(requests: int, reported: int, values) -> dict:
        counts = {f: int(v) if v is not None else None for f, v in zip(TOKEN_FIELDS, values, strict=True)}
        return {"requests": requests, "unreported": requests - reported, **counts,
                "cost_inr": cost_inr(counts["prompt_tokens"], counts["completion_tokens"])}

    by_purpose = {r[0]: block(r[1], r[2], r[3:]) for r in rows}
    totals = [sum((b[f] or 0) for b in by_purpose.values()) if any(b[f] is not None for b in by_purpose.values())
              else None for f in TOKEN_FIELDS]
    return {**block(sum(b["requests"] for b in by_purpose.values()),
                    sum(b["requests"] - b["unreported"] for b in by_purpose.values()), totals),
            "by_purpose": by_purpose, "models": sorted(m for m in models if m), "pricing": pricing()}


async def conversation_usage(db: AsyncSession, tenant_id: str, conversation_id: str) -> dict:
    """Totals for one conversation, overall and per purpose."""
    return await _summary(db, tenant_id, LlmUsage.conversation_id == conversation_id)


async def period_usage(db: AsyncSession, tenant_id: str, conversation_ids, tz=None) -> dict:
    """Totals for the dashboard over a set of conversations (a select of ids): how many of them used the LLM, and
    reported tokens per day (in ``tz``, the business's timezone) for a chart."""
    from collections import Counter

    from app.core.timeutil import as_utc

    in_period = LlmUsage.conversation_id.in_(conversation_ids)
    summary = await _summary(db, tenant_id, in_period)
    used = (await db.execute(select(func.count(func.distinct(LlmUsage.conversation_id))).where(
        LlmUsage.tenant_id == tenant_id, in_period))).scalar() or 0
    per_day: Counter[str] = Counter()
    for created, tokens in (await db.execute(select(LlmUsage.created_at, LlmUsage.total_tokens).where(
            LlmUsage.tenant_id == tenant_id, in_period, LlmUsage.total_tokens.is_not(None)))).all():
        when = as_utc(created)
        per_day[(when.astimezone(tz) if tz else when).date().isoformat()] += tokens
    return {**summary, "conversations": used,
            "daily": [{"date": d, "tokens": t} for d, t in sorted(per_day.items())]}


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
