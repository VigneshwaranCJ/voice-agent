"""Property search with Mapbox: towns and addresses outside the area list, driving time, and what must never happen
(results stored, the token logged, a failure breaking the search). Mapbox itself is replaced by a fake transport."""

import logging

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.industries.real_estate.models import Locality
from app.integrations import mapbox
from app.models import ToolExecution
from tests.conftest import agent_for
from tests.test_nearby_search import _names, _search

TOKEN = "pk.test-token"
GANAPATHY = (11.0407, 76.9778)


class FakeMapbox:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.features: list[dict] = []
        self.status = 200
        self.error: Exception | None = None
        self.minutes = 15

    def found(self, name: str, lat: float, lng: float):
        self.features.append({"properties": {"name": name}, "geometry": {"coordinates": [lng, lat]}})

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error:
            raise self.error
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "no"})
        if "geocode" in request.url.path:
            return httpx.Response(200, json={"features": self.features})
        n = len(request.url.params["destinations"].split(";"))
        return httpx.Response(200, json={"code": "Ok", "distances": [[7000.0 + i * 100 for i in range(n)]],
                                         "durations": [[self.minutes * 60.0] * n]})

    def paths(self) -> list[str]:
        return ["geocode" if "geocode" in r.url.path else "matrix" for r in self.requests]


@pytest.fixture
def box(monkeypatch) -> FakeMapbox:
    fake = FakeMapbox()
    real = httpx.AsyncClient
    monkeypatch.setattr(mapbox.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(fake.handle), **kw))
    monkeypatch.setattr(get_settings(), "mapbox_access_token", TOKEN)
    return fake


@pytest.fixture
async def sunrise(db) -> str:
    return (await agent_for(db, "sunrise-realty")).tenant_id


async def _logged(db, tenant_id: str) -> dict:
    return (await db.execute(select(ToolExecution).where(ToolExecution.tenant_id == tenant_id)
                             .order_by(ToolExecution.created_at.desc()).limit(1))).scalar_one().result


async def test_unlisted_town_is_found_and_never_stored(db, sunrise, box):
    box.found("Vellanaipatti", *GANAPATHY)
    areas = len((await db.execute(select(Locality.id))).all())
    out = await _search(db, sunrise, locality="Vellanaipatti village", bhk=2)
    assert out["nearby"][0]["distance"] == "about 7 km from Vellanaipatti"
    assert out["nearby"][0]["drive"] == "about 15 minutes by car, without traffic"
    assert "understood as 'Vellanaipatti'" in out["say"]
    assert box.paths() == ["geocode", "matrix"]
    logged = await _logged(db, sunrise)
    assert _names(logged["nearby"]) == _names(out["nearby"]) and "not_logged" in logged
    assert not any(x in str(logged) for x in ("Vellanaipatti", "7 km", "minutes"))
    assert len((await db.execute(select(Locality.id))).all()) == areas


async def test_listed_area_keeps_its_measured_distance_and_gains_driving_time(db, sunrise, box):
    out = await _search(db, sunrise, locality="Ganapathy", bhk=2)
    assert out["nearby"][0]["distance"] == "about 5 km from Ganapathy" and "15 minutes" in out["nearby"][0]["drive"]
    assert box.paths() == ["matrix"]
    logged = (await _logged(db, sunrise))["nearby"][0]
    assert logged["distance"] == "about 5 km from Ganapathy" and "drive" not in logged


async def test_no_request_when_the_area_has_homes(db, sunrise, box):
    assert (await _search(db, sunrise, locality="Saravanampatti", bhk=2))["count"] == 1
    assert (await _search(db, sunrise, max_budget_inr="50 lakhs"))["count"] > 0
    assert box.requests == []


@pytest.mark.parametrize("failure", [401, 429, 500, httpx.ConnectTimeout("t"), httpx.ConnectError("c")])
async def test_search_carries_on_when_mapbox_fails(db, sunrise, box, failure):
    box.status, box.error = (failure, None) if isinstance(failure, int) else (200, failure)
    listed = await _search(db, sunrise, locality="Ganapathy", bhk=2)
    assert listed["nearby"][0]["distance"] == "about 5 km from Ganapathy" and "drive" not in listed["nearby"][0]
    assert "isn't a known area" in (await _search(db, sunrise, locality="Vellanaipatti"))["say"]


@pytest.mark.parametrize(("said", "found"), [
    ("Xyzpur", "Vellanaipatti"),  # a guess with another name
    ("Coimbatore airport", "Coimbatore"),  # only the city, so its centre would be wrong
    ("near main road", "Trichy Road"),  # nothing but general words
])
async def test_wrong_guesses_are_not_used(db, sunrise, box, said, found):
    box.found(found, *GANAPATHY)
    out = await _search(db, sunrise, locality=said, bhk=2)
    assert out["nearby"] == [] and "isn't a known area" in out["say"]


async def test_far_town_has_nothing_nearby(db, sunrise, box):
    box.found("Villupuram", 11.94, 79.49)  # between the two cities
    out = await _search(db, sunrise, locality="Villupuram", bhk=2)
    assert out["nearby"] == [] and "in or near Villupuram" in out["say"]


async def test_what_is_sent(db, sunrise, box):
    await _search(db, sunrise, locality="call me on 98765 43210", bhk=2)
    assert box.requests == []  # never a phone number
    await _search(db, sunrise, city="Coimbatore", locality="Vellanaipatti", bhk=2)
    q = box.requests[0].url.params
    assert q["country"] == "in" and "poi" not in q["types"] and "street" not in q["types"]  # Mapbox terms 2.7.5
    assert "permanent" not in q
    west, south, east, north = map(float, q["bbox"].split(","))
    assert 76 < west < east < 78 and 10 < south < north < 12  # Coimbatore only, not Chennai


async def test_only_the_tenants_own_homes_are_measured(db, sunrise, box):
    box.found("Vellanaipatti", *GANAPATHY)
    hospital = (await agent_for(db, "carewell-hospital")).tenant_id
    out = await _search(db, hospital, locality="Vellanaipatti")
    assert out["count"] == 0 and out["nearby"] == [] and box.requests == []


async def test_token_is_never_logged(db, sunrise, box, capsys, caplog):
    with caplog.at_level(logging.INFO):
        box.found("Vellanaipatti", *GANAPATHY)
        await _search(db, sunrise, locality="Vellanaipatti", bhk=2)
        box.status = 401
        await _search(db, sunrise, locality="Vellanaipatti", bhk=2)
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err + caplog.text
    assert "mapbox_failed" in out.out + out.err + caplog.text


async def test_off_without_a_token(db, sunrise, box, monkeypatch):
    monkeypatch.setattr(get_settings(), "mapbox_access_token", "")
    out = await _search(db, sunrise, locality="Ganapathy", bhk=2)
    assert out["nearby"] and "drive" not in out["nearby"][0] and box.requests == []
