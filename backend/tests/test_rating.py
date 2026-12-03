"""Post-call rating (customer satisfaction): set by the caller, never inferred; tenant- and widget-scoped."""

import json

from tests.conftest import agent_for, login, say


def _chat(client, agent_id, h, llm) -> str:
    llm.queue(say("Hello!"))
    return client.post(f"/api/v1/agents/{agent_id}/chat", json={"text": "hi"}, headers=h).json()["conversation_id"]


async def test_test_chat_rating_shows_on_call_and_dashboard(client, db, llm):
    sunrise = await agent_for(db, "sunrise-realty")
    h = login(client, "admin@sunrise.local")
    before = client.get("/api/v1/analytics/overview", headers=h).json()
    conv = _chat(client, sunrise.id, h, llm)
    assert client.get(f"/api/v1/conversations/{conv}", headers=h).json()["conversation"]["satisfaction"] is None
    r = client.post(f"/api/v1/conversations/{conv}/rating", json={"score": 4}, headers=h)
    assert r.status_code == 200 and r.json() == {"ok": True, "satisfaction": 4}
    assert client.post(f"/api/v1/conversations/{conv}/rating", json={"score": 5}, headers=h).status_code == 200  # replaces
    assert client.get(f"/api/v1/conversations/{conv}", headers=h).json()["conversation"]["satisfaction"] == 5
    assert next(c for c in client.get("/api/v1/conversations", headers=h).json() if c["id"] == conv)["satisfaction"] == 5
    after = client.get("/api/v1/analytics/overview", headers=h).json()
    assert after["satisfaction_ratings"] == before["satisfaction_ratings"] + 1
    assert after["customer_satisfaction"] is not None


async def test_rating_must_be_1_to_5(client, db, llm):
    sunrise = await agent_for(db, "sunrise-realty")
    h = login(client, "admin@sunrise.local")
    conv = _chat(client, sunrise.id, h, llm)
    for bad in (0, 6, "great", None):
        assert client.post(f"/api/v1/conversations/{conv}/rating", json={"score": bad}, headers=h).status_code == 422


async def test_rating_is_tenant_isolated(client, db, llm):
    sunrise = await agent_for(db, "sunrise-realty")
    conv = _chat(client, sunrise.id, login(client, "admin@sunrise.local"), llm)
    other = login(client, "admin@carewell.local")
    assert client.post(f"/api/v1/conversations/{conv}/rating", json={"score": 1}, headers=other).status_code == 404


async def test_widget_visitor_rates_only_their_widget_chat(client, db, llm):
    sunrise = await agent_for(db, "sunrise-realty")
    carewell = await agent_for(db, "carewell-hospital")
    for a in (sunrise, carewell):
        a.public_widget_enabled = True
    await db.commit()
    tok = client.post(f"/api/v1/public/agents/{sunrise.id}/session").json()["token"]
    plain = {"Content-Type": "text/plain;charset=UTF-8"}
    llm.queue(say("Hi from the widget"))
    conv = client.post("/api/v1/public/chat", content=json.dumps({"text": "hi", "token": tok}), headers=plain).json()["conversation_id"]

    def rate(conv_id, token, score=5):
        return client.post(f"/api/v1/public/chat/{conv_id}/rating", content=json.dumps({"token": token, "score": score}), headers=plain)

    assert rate(conv, tok).json() == {"ok": True, "satisfaction": 5}
    assert rate(conv, tok, 9).status_code == 422
    assert rate(conv, "not-a-token").status_code == 401
    # Another agent's widget token can't rate it, and a widget can't rate a dashboard test chat.
    other_tok = client.post(f"/api/v1/public/agents/{carewell.id}/session").json()["token"]
    assert rate(conv, other_tok).status_code == 404
    test_chat = _chat(client, sunrise.id, login(client, "admin@sunrise.local"), llm)
    assert rate(test_chat, tok).status_code == 404
