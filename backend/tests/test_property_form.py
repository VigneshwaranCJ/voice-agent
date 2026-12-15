"""The dashboard's property form: what it saves is what the voice agent offers."""

from sqlalchemy import select

from app.context.state import ConversationState
from app.industries.real_estate.models import Property
from app.models import AuditLog
from app.tools.registry import ToolContext, execute_tool
from tests.conftest import agent_for, login

URL = "/api/v1/data/properties"


async def _offered(db, tenant_id: str, **args) -> list[str]:
    state = ConversationState(conversation_id="t", tenant_id=tenant_id, agent_id="t", channel="web_text", language="en-IN")
    ctx = ToolContext(db=db, tenant_id=tenant_id, agent_id="t", state=state)
    return [p["name"] for p in (await execute_tool(ctx, "search_properties", args, ["search_properties"]))["properties"]]



async def test_edit_changes_what_the_agent_offers(client, db):
    tenant = (await agent_for(db, "sunrise-realty")).tenant_id
    h = login(client, "admin@sunrise.local")
    row = next(p for p in client.get(URL, headers=h).json() if p["locality"] == "Peelamedu" and p["bhk"] == 2)
    ask = {"locality": "Peelamedu", "bhk": 2}
    assert await _offered(db, tenant, **ask) == [row["name"]]
    # The form sends the whole row back with the changes.
    r = client.put(f"{URL}/{row['id']}", headers=h, json={**row, "status": "sold_out", "units_available": 0})
    assert r.status_code == 200
    db.expire_all()
    assert await _offered(db, tenant, **ask) == []
    assert {**row, "status": "sold_out", "units_available": 0} == r.json()
    log = (await db.execute(select(AuditLog).where(AuditLog.resource_type == "property"))).scalars().one()
    assert (log.tenant_id, log.action, log.resource_id) == (tenant, "update", row["id"])


async def test_added_property_is_offered(client, db):
    tenant = (await agent_for(db, "sunrise-realty")).tenant_id
    h = login(client, "admin@sunrise.local")
    new = {"name": "  Sunrise Grove 2BHK ", "property_type": "apartment", "bhk": 2, "city": "Coimbatore",
           "locality": "Ganapathy", "price_min": 5_500_000, "price_max": 6_000_000, "units_available": 4}
    r = client.post(URL, headers=h, json=new)
    assert r.status_code == 201 and r.json()["name"] == "Sunrise Grove 2BHK"
    assert await _offered(db, tenant, locality="Ganapathy", bhk=2) == ["Sunrise Grove 2BHK"]


async def test_bad_values_are_refused(client, db):
    h = login(client, "admin@sunrise.local")
    row = client.get(URL, headers=h).json()[0]
    for bad in ({"status": "sold out"}, {"units_available": -1}, {"name": "  "}, {"bhk": 0}, {"area_sqft": 0}):
        assert client.put(f"{URL}/{row['id']}", headers=h, json={**row, **bad}).status_code == 422, bad


async def test_only_this_business_and_its_admins_can_edit(client, db):
    h = login(client, "admin@sunrise.local")
    row = client.get(URL, headers=h).json()[0]
    other = login(client, "admin@carewell.local")
    assert client.put(f"{URL}/{row['id']}", headers=other, json={**row, "name": "Hacked"}).status_code == 404
    staff = {"email": "staff-p@example.com", "role": "tenant_agent", "password": "Staff-Password-123", "full_name": "S"}
    assert client.post("/api/v1/users", headers=h, json=staff).status_code == 201
    s = login(client, staff["email"], staff["password"])
    assert client.get(URL, headers=s).status_code == 200
    assert client.put(f"{URL}/{row['id']}", headers=s, json=row).status_code == 403
    assert client.post(URL, headers=s, json=row).status_code == 403
    saved = (await db.execute(select(Property).where(Property.id == row["id"]))).scalar_one()
    assert saved.name == row["name"]
