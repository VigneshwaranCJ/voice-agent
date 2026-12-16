"""Mapbox lookups made while a caller waits: where a place is, and the drive from it. Off until MAPBOX_ACCESS_TOKEN is set.

Mapbox's Product Terms shape this module:
- results may not be stored or cached (1.9, 2.7.2, 2.10.1), so callers keep them out of the tool log too;
- points of interest and streets may only be used with a Mapbox map and never for lead generation (2.7.5, 3.54), so only
  areas, towns and addresses are looked up.

Every failure returns None and the search carries on without Mapbox. The token travels in the URL, so URLs and httpx
error texts (which include them) are never logged.
"""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.logging import log

logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines print whole URLs, token included

BASE = "https://api.mapbox.com"
TIMEOUT = 2.5  # seconds per request; a search makes at most two, inside the tool's own time limit
TYPES = "place,locality,neighborhood,address"
MAX_DESTINATIONS = 24  # the Matrix API takes 25 points, and one is the start
Point = tuple[float, float]  # (lat, lng)


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lng: float


def enabled() -> bool:
    return bool(get_settings().mapbox_access_token)


async def _get(path: str, params: dict) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get(BASE + path, params=params | {"access_token": get_settings().mapbox_access_token})
        if r.status_code != 200:
            log.warning("mapbox_failed", status=r.status_code)  # 401/403: the token; 429: too many requests
            return None
        body = r.json()
        return body if isinstance(body, dict) else None
    except (httpx.HTTPError, ValueError) as e:
        log.warning("mapbox_failed", error=type(e).__name__)
        return None


def _same_place(said: str, name: str) -> bool:
    """Mapbox always returns its best guess, so a word the caller said must be in the name it found. Other scripts can't
    be compared with the English name; the agent names the place it found, so the caller can correct it."""
    words = re.findall(r"[a-z]{3,}", said.lower())
    if not words:
        return not said.isascii()
    generic = {"near", "area", "road", "street", "nagar", "town", "city", "the", "main", "cross", "new", "old"}
    return any(w in re.findall(r"[a-z]{3,}", name.lower()) for w in set(words) - generic)


async def find_place(said: str, box: tuple[float, float, float, float]) -> Place | None:
    """The area, town or address meant by `said` inside `box` (min lat, min lng, max lat, max lng)."""
    if not enabled() or re.search(r"\d{6}", re.sub(r"[\s-]", "", said)):  # never send what may be a phone number
        return None
    lat0, lng0, lat1, lng1 = box
    body = await _get("/search/geocode/v6/forward", {
        "q": said[:200], "country": "in", "language": "en", "types": TYPES, "limit": 5, "autocomplete": "false",
        "bbox": f"{lng0:.4f},{lat0:.4f},{lng1:.4f},{lat1:.4f}"})
    for f in (body or {}).get("features") or []:
        try:
            name, (lng, lat) = f["properties"]["name"], f["geometry"]["coordinates"][:2]
            if _same_place(said, name) and lat0 <= lat <= lat1 and lng0 <= lng <= lng1:
                return Place(name, float(lat), float(lng))
        except (KeyError, TypeError, ValueError):
            continue
    return None


async def drives(start: Point, ends: Sequence[Point]) -> list[tuple[float, int] | None] | None:
    """(km, minutes) by car from `start` to each end; None for an end with no route, or None when Mapbox can't answer."""
    if not enabled() or not ends or len(ends) > MAX_DESTINATIONS:
        return None
    points = ";".join(f"{lng:.5f},{lat:.5f}" for lat, lng in (start, *ends))
    body = await _get(f"/directions-matrix/v1/mapbox/driving/{points}", {
        "sources": "0", "destinations": ";".join(str(i + 1) for i in range(len(ends))),
        "annotations": "distance,duration"})
    try:
        metres, seconds = body["distances"][0], body["durations"][0]
        if len(metres) != len(ends) or len(seconds) != len(ends):
            return None
        return [None if m is None or s is None else (m / 1000, max(1, round(s / 60)))
                for m, s in zip(metres, seconds, strict=True)]
    except (KeyError, TypeError, IndexError):
        return None
