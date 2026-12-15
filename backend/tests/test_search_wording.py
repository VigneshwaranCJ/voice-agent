"""search_properties understands budgets, types and places however the model sends them, and never comes back empty
without saying what is closest."""

import pytest
from sqlalchemy import select

from app.industries.real_estate.models import Property
from app.models import Tenant
from tests.conftest import agent_for
from tests.test_nearby_search import _names, _search


@pytest.fixture
async def sunrise(db) -> str:
    """Sunrise Realty with a 26 lakh home that a caller with 50 lakhs must hear about."""
    tid = (await agent_for(db, "sunrise-realty")).tenant_id
    db.add(Property(tenant_id=tid, name="Budget Home", property_type="apartment", bhk=1, city="Kovai", locality="Singanallur",
                    price_min=2_600_000, price_max=3_000_000, units_available=3))
    await db.commit()
    return tid


@pytest.mark.parametrize("budget", [5_000_000, 5_000_000.0, "5000000", "50,00,000", 50, "50", "50 lakhs", "50L", "₹50 lakh",
                                    "Rs. 50 lakh rupees", "0.5 crore", "50 லட்சம்"])
async def test_under_fifty_lakh_however_it_is_sent(db, sunrise, budget):
    r = await _search(db, sunrise, max_budget_inr=budget)
    assert _names(r["properties"]) == ["Sunrise Enclave Plots", "Budget Home", "Sunrise Meadows 2BHK"]


@pytest.mark.parametrize("extra", [
    {"property_type": "flat"}, {"property_type": "Flats"}, {"property_type": "house"}, {"property_type": "apartments"},
    {"property_type": "flat", "city": "Coimbatore"}, {"property_type": "flat", "locality": "Coimbatore"},
    {"property_type": "flat", "min_budget_inr": 50}, {"property_type": "flat", "bhk": "1 BHK"},
])
async def test_the_26_lakh_home_is_always_offered(db, sunrise, extra):
    assert "Budget Home" in _names((await _search(db, sunrise, max_budget_inr=50, **extra))["properties"])


async def test_types_and_places(db, sunrise):
    assert _names((await _search(db, sunrise, property_type="land"))["properties"]) == ["Sunrise Enclave Plots"]
    assert _names((await _search(db, sunrise, property_type="plots", bhk=2))["properties"]) == ["Sunrise Enclave Plots"]
    assert len((await _search(db, sunrise, property_type="properties"))["properties"]) == 5
    # An area sent as the city still finds that area.
    assert _names((await _search(db, sunrise, city="Peelamedu", bhk=2))["properties"]) == ["Sunrise Heights 2BHK"]


async def test_no_match_lists_the_closest_and_how_they_differ(db, sunrise):
    r = await _search(db, sunrise, city="Coimbatore", bhk=3, max_budget_inr="50 lakhs")
    assert (r["count"], r["properties"]) == (0, [])
    assert r["closest"] and all(p["differs"] and p["status"] != "sold_out" for p in r["closest"])
    assert all(p["city"] in ("Coimbatore", "Kovai") for p in r["closest"])
    r = await _search(db, sunrise, city="Madurai")
    assert r["closest"] == [] and "city" in r["say"]


async def test_unreadable_budget_is_reported(db, sunrise):
    assert "max_budget_inr" in (await _search(db, sunrise, max_budget_inr="cheap"))["error"]


async def test_closest_stays_inside_the_tenant_and_published(db, sunrise):
    other = (await db.execute(select(Tenant).where(Tenant.slug == "carewell-hospital"))).scalar_one()
    for tid, name, published in ((other.id, "Other Business", True), (sunrise, "Hidden", False)):
        db.add(Property(tenant_id=tid, name=name, property_type="villa", bhk=9, city="Coimbatore", locality="Peelamedu",
                        price_min=1_000_000, price_max=1_000_000, units_available=1, is_published=published))
    await db.commit()
    r = await _search(db, sunrise, bhk=9)
    assert r["properties"] == [] and not {"Other Business", "Hidden"} & set(_names(r["closest"]))
