"""Property search by area: other spellings, nearby projects when an area has none, sold-out and over-budget homes."""

import pytest
from sqlalchemy import delete, select

from app.context.state import ConversationState
from app.industries.real_estate.models import Locality, Property
from app.industries.real_estate.places import (
    _measured_km,
    add_starter_areas,
    dist_km,
    find_area,
    load_areas,
    road_km,
    starter_areas,
)
from app.models import Tenant
from app.tools.registry import ToolContext, execute_tool
from tests.conftest import agent_for


async def _search(db, tenant_id: str, **args) -> dict:
    state = ConversationState(conversation_id="t", tenant_id=tenant_id, agent_id="t", channel="web_text", language="en-IN")
    ctx = ToolContext(db=db, tenant_id=tenant_id, agent_id="t", state=state)
    return await execute_tool(ctx, "search_properties", args, ["search_properties"])


def _names(rows: list[dict]) -> list[str]:
    return [r["name"] for r in rows]


@pytest.fixture
async def sunrise(db) -> str:
    return (await agent_for(db, "sunrise-realty")).tenant_id


async def test_empty_area_offers_the_closest_projects(db, sunrise):
    out = await _search(db, sunrise, locality="Ganapathy", bhk=2)
    assert out["count"] == 0 and out["properties"] == []
    assert _names(out["nearby"]) == ["Sunrise Heights 2BHK", "Sunrise Meadows 2BHK"]
    assert out["nearby"][0]["distance"] == "about 5 km from Ganapathy"
    assert "Ganapathy" in out["say"]


@pytest.mark.parametrize("said", ["கணபதி", "Ganapathi", "near Ganapathy", "GANAPATHY area", "Ganapaty"])
async def test_area_is_understood_however_it_is_said(db, sunrise, said):
    assert _names((await _search(db, sunrise, locality=said, bhk=2))["nearby"])[0] == "Sunrise Heights 2BHK"


@pytest.mark.parametrize("said", ["Saravanampatty", "சரவணம்பட்டி"])
async def test_other_spelling_finds_the_areas_own_projects(db, sunrise, said):
    out = await _search(db, sunrise, locality=said)
    assert _names(out["properties"]) == ["Sunrise Meadows 2BHK", "Sunrise Meadows 3BHK"] and "nearby" not in out


async def test_city_nickname_and_wrong_city(db, sunrise):
    assert (await _search(db, sunrise, city="Kovai", bhk=2))["count"] == 2
    assert (await _search(db, sunrise, city="கோயம்புத்தூர்", bhk=2))["count"] == 2
    assert (await _search(db, sunrise, city="Chennai", locality="Peelamedu", bhk=2))["count"] == 1


async def test_slightly_over_budget_is_offered_and_marked(db, sunrise):
    out = await _search(db, sunrise, locality="Ganapathy", bhk=2, max_budget_inr=5_000_000)
    assert _names(out["nearby"]) == ["Sunrise Meadows 2BHK"]
    assert out["nearby"][0]["over_budget"] == "starts ₹2.0 lakh above the caller's budget"
    within = await _search(db, sunrise, locality="Saravanampatti", bhk=2, max_budget_inr=6_000_000)
    assert "over_budget" not in within["properties"][0]
    assert (await _search(db, sunrise, locality="Saravanampatti", bhk=2, max_budget_inr=4_500_000))["count"] == 0


async def test_sold_out_is_named_but_not_offered(db, sunrise):
    out = await _search(db, sunrise, locality="Peelamedu", bhk=3)
    assert out["count"] == 0 and out["sold_out"] == ["Sunrise Heights 3BHK"]
    assert _names(out["nearby"]) == ["Sunrise Meadows 3BHK"]


async def test_far_and_unknown_areas_are_not_guessed(db, sunrise):
    far = await _search(db, sunrise, locality="Tambaram", bhk=2)
    assert far["nearby"] == [] and "in or near Tambaram" in far["say"]
    unknown = await _search(db, sunrise, locality="Xyzpur")
    assert unknown["nearby"] == [] and "isn't a known area" in unknown["say"]


async def test_search_still_works_without_an_area_list(db, sunrise):
    await db.execute(delete(Locality).where(Locality.tenant_id == sunrise))
    assert (await _search(db, sunrise, locality="Saravanampatti", bhk=2))["count"] == 1
    assert (await _search(db, sunrise, locality="Ganapathy", bhk=2))["nearby"] == []


async def test_areas_and_projects_stay_inside_the_tenant(db, sunrise):
    other = Tenant(name="Other Homes", slug="other-homes", industry="real_estate", settings={})
    db.add(other)
    await db.flush()
    # A cheaper flat right in Ganapathy, and an area only the other business has listed.
    db.add(Property(tenant_id=other.id, name="Other Flat", property_type="apartment", bhk=2, city="Coimbatore",
                    locality="Ganapathy", price_min=3_000_000, price_max=3_500_000, units_available=5))
    db.add(Locality(tenant_id=other.id, name="Secret Layout", city="Coimbatore", aliases=[], lat=11.03, lng=76.99))
    await db.flush()
    mine = await _search(db, sunrise, locality="Ganapathy", bhk=2)
    assert mine["count"] == 0 and "Other Flat" not in _names(mine["nearby"])
    assert "isn't a known area" in (await _search(db, sunrise, locality="Secret Layout"))["say"]
    theirs = await _search(db, other.id, locality="Secret Layout", bhk=2)
    assert not any("Sunrise" in n for n in _names(theirs["properties"] + theirs["nearby"]))


async def test_starter_areas_are_added_once_and_keep_edits(db, sunrise):
    assert await add_starter_areas(db, sunrise) == 0  # the demo business was seeded with them
    row = (await db.execute(select(Locality).where(Locality.tenant_id == sunrise, Locality.name == "Ganapathy"))).scalar_one()
    row.aliases = ["Edited"]
    await db.execute(delete(Locality).where(Locality.tenant_id == sunrise, Locality.name == "Adyar"))
    assert await add_starter_areas(db, sunrise, ["Coimbatore"]) == 0
    assert await add_starter_areas(db, sunrise) == 1
    assert row.aliases == ["Edited"]


async def test_every_shipped_name_means_one_area(db, sunrise):
    areas = await load_areas(db, sunrise)
    for a in starter_areas():
        for said in (a["name"], *a["aliases"]):
            found = find_area(said, areas, a["city"])
            assert found and found.name == a["name"], said
    by = {a.name: a for a in areas}
    assert road_km(by["Ganapathy"], by["Peelamedu"]) == road_km(by["Peelamedu"], by["Ganapathy"]) > 0


async def test_distances_are_measured_by_road_and_estimated_for_other_areas(db, sunrise):
    by = {a.name: a for a in await load_areas(db, sunrise)}
    g, p = by["Ganapathy"], by["Peelamedu"]
    assert 4.3 <= road_km(g, p) <= 5.3  # 4.8 km by road; the old estimate said 3.4
    assert road_km(by["Hope College"], p) < 5  # a single point beside the divided Avinashi Road said 7.5
    assert road_km(g, g) == 0
    moved = Locality(name="Ganapathy", city="Coimbatore", aliases=[], lat=g.lat + 0.01, lng=g.lng)
    assert road_km(moved, p) == pytest.approx(4.3, abs=0.3)  # not shipped: straight line x 1.35
    # Every shipped area has a distance to every other one in its city, never shorter than the straight line.
    measured = _measured_km()
    for city in {a.city for a in by.values()}:
        group = [a for a in by.values() if a.city == city]
        for i, a in enumerate(group):
            for b in group[:i]:
                km = measured[frozenset(((a.lat, a.lng), (b.lat, b.lng)))]
                assert km >= dist_km(a, b) - 0.5, (a.name, b.name)
