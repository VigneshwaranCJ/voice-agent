"""Areas callers name, and how far apart they are. Areas come from the business's `localities` table and road distances
from a file made once from OpenStreetMap (scripts/build_road_distances.py). With a Mapbox token, places that aren't in
the table are looked up while the caller waits, and driving times are added."""

import difflib
import json
import re
from collections.abc import Sequence
from functools import lru_cache
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.industries.real_estate.models import Locality
from app.integrations import mapbox

NEARBY_KM = 10  # by road
ROAD_FACTOR = 1.35  # road / straight line, for areas without a measured road distance
_FUZZY = 0.85  # "Saravanampatty" / "Saravanampatti" scores 0.93; different real areas stay below this
_CITY_ALIASES = {"kovai": "Coimbatore", "cbe": "Coimbatore", "கோவை": "Coimbatore", "கோயம்புத்தூர்": "Coimbatore",
                 "madras": "Chennai", "சென்னை": "Chennai"}
_AREAS_FILE = Path(__file__).parent / "data" / "areas_tn.json"
_ROADS_FILE = Path(__file__).parent / "data" / "road_km_tn.json"


def _words(text: str) -> str:
    """Lower case, punctuation as spaces, and without "near" or "area"."""
    text = re.sub(r"[.,'()/\-]", " ", text.lower())
    return " ".join(w for w in text.split() if w not in ("near", "area"))


def _key(text: str) -> str:
    return _words(text).replace(" ", "")  # "R.S. Puram" = "RS Puram"


def resolve_city(said: str | None) -> str | None:
    """The city's usual name ("Kovai" -> "Coimbatore"); anything unknown is returned as said."""
    said = (said or "").strip()
    return _CITY_ALIASES.get(said.lower(), said) or None


def find_area(said: str | None, areas: Sequence[Locality], city: str | None = None) -> Locality | None:
    """The area meant by what the caller said: exact name or alias, then a name inside the text, then a close
    spelling. An area in `city` wins; None when nothing matches or two areas match equally well."""
    if not said or not _key(said):
        return None
    if city:
        in_city = find_area(said, [a for a in areas if a.city.lower() == city.lower()])
        if in_city:
            return in_city
    key, text = _key(said), f" {_words(said)} "
    names = [(name, a) for a in areas for name in (a.name, *a.aliases)]
    for found in ({a.id: a for n, a in names if _key(n) == key},
                  {a.id: a for n, a in names if f" {_words(n)} " in text}):  # "OMR Thoraipakkam"
        if found:
            return next(iter(found.values())) if len(found) == 1 else None
    best: dict[str, tuple[float, Locality]] = {}
    for name, a in names:
        score = difflib.SequenceMatcher(None, key, _key(name)).ratio()
        if score >= _FUZZY and score > best.get(a.id, (0.0, a))[0]:
            best[a.id] = (score, a)
    ranked = sorted(best.values(), key=lambda x: x[0], reverse=True)
    if not ranked or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    return ranked[0][1]


@lru_cache(maxsize=1)
def _measured_km() -> dict[frozenset, float]:
    """Road distances by the two positions, so an area a business has moved or added isn't given a wrong one."""
    out = {}
    for city in json.loads(_ROADS_FILE.read_text(encoding="utf-8"))["cities"].values():
        spots = [(lat, lng) for _, lat, lng in city["areas"]]
        for i, row in enumerate(city["km"]):
            out.update({frozenset((spots[i], spots[j])): km for j, km in enumerate(row)})
    return out


def dist_km(a: Locality, b: Locality) -> float:
    """Straight line between two areas (haversine)."""
    dlat, dlng = radians(b.lat - a.lat), radians(b.lng - a.lng)
    h = sin(dlat / 2) ** 2 + cos(radians(a.lat)) * cos(radians(b.lat)) * sin(dlng / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def road_km(a: Locality, b: Locality) -> float:
    """Road distance between two areas: measured on OpenStreetMap for the shipped areas, else estimated from the
    straight line (haversine)."""
    measured = _measured_km().get(frozenset(((round(a.lat, 5), round(a.lng, 5)), (round(b.lat, 5), round(b.lng, 5)))))
    if measured is not None:
        return measured
    return round(dist_km(a, b) * ROAD_FACTOR, 1)


async def find_outside(said: str, areas: Sequence[Locality]) -> Locality | None:
    """A town or address that isn't in the business's list, looked up on Mapbox around `areas`. Never saved."""
    if not areas:
        return None
    pad = 0.1  # degrees, about 11 km: as far as a place can be and still have a project nearby
    lats, lngs = [a.lat for a in areas], [a.lng for a in areas]
    place = await mapbox.find_place(said, (min(lats) - pad, min(lngs) - pad, max(lats) + pad, max(lngs) + pad))
    if not place or place.name.lower() in {a.city.lower() for a in areas}:
        return None  # "Coimbatore airport" finds only the city, whose centre is the wrong place to measure from
    return Locality(name=place.name, city="", aliases=[], lat=place.lat, lng=place.lng)


async def drives_from(start: Locality, areas: Sequence[Locality]) -> dict[str, tuple[float, int]]:
    """(km, minutes) by car to the closest of `areas`, by area id. Empty without Mapbox."""
    close = sorted({a.id: a for a in areas if dist_km(start, a) <= NEARBY_KM}.values(), key=lambda a: dist_km(start, a))
    close = close[:mapbox.MAX_DESTINATIONS]
    found = await mapbox.drives((start.lat, start.lng), [(a.lat, a.lng) for a in close]) or []
    return {a.id: d for a, d in zip(close, found) if d}


async def load_areas(db: AsyncSession, tenant_id: str) -> Sequence[Locality]:
    return (await db.execute(select(Locality).where(
        Locality.tenant_id == tenant_id, Locality.is_active.is_(True)))).scalars().all()


@lru_cache(maxsize=1)
def starter_areas() -> list[dict]:
    return json.loads(_AREAS_FILE.read_text(encoding="utf-8"))["areas"]


async def add_starter_areas(db: AsyncSession, tenant_id: str, cities: Sequence[str] | None = None) -> int:
    """Copy the shipped areas into a business's table. Areas it already has are left as they are. Doesn't commit."""
    have = {(c.lower(), n.lower()) for c, n in (await db.execute(select(Locality.city, Locality.name).where(
        Locality.tenant_id == tenant_id))).all()}
    wanted = {c.lower() for c in cities} if cities else None
    new = [a for a in starter_areas() if (wanted is None or a["city"].lower() in wanted)
           and (a["city"].lower(), a["name"].lower()) not in have]
    db.add_all(Locality(tenant_id=tenant_id, **a) for a in new)
    return len(new)
