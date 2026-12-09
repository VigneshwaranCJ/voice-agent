"""Regression tests for the December 2026 codebase audit (see docs/REVIEW_FIXES.md, "Audit 2")."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.analysis import agent as analysis_mod
from app.api import sarvam_agents as sa_mod
from app.context.state import ConversationState
from app.core.config import get_settings
from app.industries.healthcare.models import Doctor, DoctorSlot
from app.industries.healthcare.tools import _find_appt
from app.industries.real_estate.models import Property
from app.industries.real_estate.tools import AssignArgs, PropertyIdArgs, assign_sales_executive, get_property_details
from app.integrations.connections import BlockedHost, check_host
from app.models import Appointment, Conversation, EscalationRecord, Lead, SarvamAgentLink, Tenant
from app.tools.common import create_escalation
from app.tools.registry import ToolContext
from tests.conftest import TENANT_PW, agent_for, login


async def _ctx(db, slug: str, conversation_id: str = "conv-audit") -> ToolContext:
    agent = await agent_for(db, slug)
    if not await db.get(Conversation, conversation_id):
        db.add(Conversation(id=conversation_id, tenant_id=agent.tenant_id, agent_id=agent.id, channel="web_text"))
        await db.commit()
    state = ConversationState(conversation_id=conversation_id, tenant_id=agent.tenant_id, agent_id=agent.id)
    return ToolContext(db=db, tenant_id=agent.tenant_id, agent_id=agent.id, state=state)


# A disabled business loses dashboard, widget and voice-tool access at once, not at its next login.
async def test_disabled_business_is_locked_out_everywhere(client, db):
    agent = await agent_for(db, "sunrise-realty")
    h = login(client, "admin@sunrise.local")
    client.put(f"/api/v1/agents/{agent.id}/sarvam", json={"org_id": "o", "workspace_id": "w", "app_id": "a",
                                                           "enabled": True}, headers=h)
    token = client.post(f"/api/v1/agents/{agent.id}/sarvam/token", headers=h).json()["token"]
    widget = client.post(f"/api/v1/public/agents/{agent.id}/session").json()["token"]

    tenant = await db.get(Tenant, agent.tenant_id)
    tenant.is_active = False
    await db.commit()

    assert client.get("/api/v1/agents", headers=h).status_code == 403
    assert client.post(f"/api/v1/public/agents/{agent.id}/session").status_code == 404
    assert client.post("/api/v1/public/chat", json={"token": widget, "text": "hi"}).status_code == 404
    assert client.post("/api/v1/sarvam/tools/get_business_info", json={},
                       headers={"Authorization": f"Bearer {token}"}).status_code == 401
    # Other businesses are unaffected.
    assert client.get("/api/v1/agents", headers=login(client, "admin@carewell.local")).status_code == 200


# The analyst must never fail the request that ends a call, even on a database error.
async def test_analyst_never_raises(db, monkeypatch):
    ctx = await _ctx(db, "sunrise-realty")

    async def boom(*args, **kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(analysis_mod.Evidence, "load", boom)
    assert await analysis_mod.analyse_conversation(db, ctx.tenant_id, ctx.conversation_id) is None


# Two tool calls of one Sarvam call arriving together both get the same conversation, not a 500.
async def test_concurrent_interaction_reuses_the_conversation(client, db):
    agent = await agent_for(db, "sunrise-realty")
    tenant_id = agent.tenant_id
    link = SarvamAgentLink(tenant_id=tenant_id, agent_id=agent.id, enabled=True)
    db.add(link)
    await db.commit()
    first = await sa_mod._conversation_for(db, link, "int-race")

    real_get = db.get
    calls = {"n": 0}

    async def stale_get(model, ident, **kw):  # the other request hasn't committed yet when this one looks
        calls["n"] += 1
        return None if calls["n"] == 1 else await real_get(model, ident, **kw)

    db.get = stale_get
    try:
        assert await sa_mod._conversation_for(db, link, "int-race") == first
    finally:
        db.get = real_get
    assert link.tenant_id == tenant_id  # still usable by the caller after the rollback
    n = (await db.execute(select(func.count()).select_from(Conversation).where(Conversation.id == first))).scalar_one()
    assert n == 1


# Cancel/reschedule only find upcoming bookings.
async def test_past_appointments_cannot_be_cancelled(db):
    ctx = await _ctx(db, "carewell-hospital")
    past = Appointment(tenant_id=ctx.tenant_id, kind="doctor_consultation", resource_type="doctor", resource_id="d",
                       starts_at=datetime.now(UTC) - timedelta(days=2), ends_at=datetime.now(UTC) - timedelta(days=2),
                       contact_name="A", contact_phone="9876543210")
    db.add(past)
    await db.commit()
    assert await _find_appt(ctx, None, "9876543210") is None
    past.starts_at = datetime.now(UTC) + timedelta(days=2)
    await db.commit()
    assert (await _find_appt(ctx, None, "9876543210")).id == past.id


# A transfer tool called twice in one call opens (and emails) one escalation per reason.
async def test_repeated_transfer_reuses_the_open_escalation(db):
    ctx = await _ctx(db, "sunrise-realty")
    a = await create_escalation(ctx, "customer_request", "wants a person")
    b = await create_escalation(ctx, "customer_request", "asked again")
    c = await create_escalation(ctx, "emergency", "chest pain", "critical")
    assert a.id == b.id and c.id != a.id
    n = (await db.execute(select(func.count()).select_from(EscalationRecord).where(
        EscalationRecord.conversation_id == ctx.conversation_id))).scalar_one()
    assert n == 2


async def test_model_cannot_reassign_other_conversations_leads(db):
    ctx = await _ctx(db, "sunrise-realty")
    other = Lead(tenant_id=ctx.tenant_id, conversation_id=None, name="X", phone="9000000009", interest="villa",
                 assigned_to="Somebody")
    db.add(other)
    await db.commit()
    await assign_sales_executive(ctx, AssignArgs(locality="Vadavalli", lead_id=other.id))
    await db.refresh(other)
    assert other.assigned_to == "Somebody"


async def test_unpublished_property_stays_private(db):
    ctx = await _ctx(db, "sunrise-realty")
    prop = (await db.execute(select(Property).where(Property.tenant_id == ctx.tenant_id))).scalars().first()
    assert (await get_property_details(ctx, PropertyIdArgs(property_id=prop.id)))["ok"]
    prop.is_published = False
    await db.commit()
    assert not (await get_property_details(ctx, PropertyIdArgs(property_id=prop.id)))["ok"]
    assert not (await get_property_details(ctx, PropertyIdArgs(property_id=prop.name)))["ok"]


async def test_slot_generation_end_of_day_no_duplicates_and_validation(client, db):
    h = login(client, "admin@carewell.local")
    agent = await agent_for(db, "carewell-hospital")
    doc = (await db.execute(select(Doctor).where(Doctor.tenant_id == agent.tenant_id))).unique().scalars().first()
    url = f"/api/v1/data/doctors/{doc.id}/slots/generate"
    # end_hour=24 means "until midnight": it used to give no slots at all.
    r = client.post(url, json={"days": 2, "start_hour": 22, "end_hour": 24, "minutes": 30}, headers=h)
    assert r.status_code == 200 and r.json()["created"] > 0
    again = client.post(url, json={"days": 2, "start_hour": 22, "end_hour": 24, "minutes": 30}, headers=h)
    assert again.json()["created"] == 0
    assert client.post(url, json={"start_hour": 15, "end_hour": 10}, headers=h).status_code == 422
    assert client.post(url, json={"timezone": "Mars/Base"}, headers=h).status_code == 422
    starts = (await db.execute(select(DoctorSlot.starts_at).where(DoctorSlot.doctor_id == doc.id))).scalars().all()
    assert len(starts) == len(set(starts))


async def test_test_connection_refuses_internal_hosts_in_production(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "environment", "production")
    for host in ("127.0.0.1", "169.254.169.254", "10.1.2.3", "::1", "0.0.0.0"):
        with pytest.raises(BlockedHost):
            await check_host(host)
    await check_host("8.8.8.8")  # a public address is fine
    monkeypatch.setattr(s, "allow_private_integration_hosts", True)
    await check_host("10.1.2.3")
    with pytest.raises(BlockedHost):
        await check_host("169.254.169.254")  # the metadata service never


async def test_repeated_wrong_passwords_are_throttled(client):
    for _ in range(10):
        assert client.post("/api/v1/auth/login", json={"email": "admin@sunrise.local",
                                                       "password": "wrong-password"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": "admin@sunrise.local", "password": TENANT_PW})
    assert r.status_code == 429


async def test_input_validation(client, db):
    h = login(client, "admin@sunrise.local")
    assert client.get("/api/v1/analytics/overview?days=0", headers=h).status_code == 422
    bad = {"name": "X", "property_type": "villa", "city": "C", "locality": "L", "price_min": 900, "price_max": 100}
    assert client.post("/api/v1/data/properties", json=bad, headers=h).status_code == 422
