"""Work out the road distance between every two shipped areas of a city, once, and save them with the app.

Run from backend/ after changing app/industries/real_estate/data/areas_tn.json:
    uv run python scripts/build_road_distances.py

One point per area isn't enough: beside a divided road it can land on the wrong side, and a 2 km trip becomes 8 km of
U-turns. So each area is measured from 5 points and the middle value of all trips, both ways, is kept.

Uses OpenStreetMap roads through an OSRM server. The default is OSRM's public demo server, which is fine for this rare,
small job (about 100 slow requests); set --server to use your own. Only area positions are sent. No map service is used in calls.
"""

import argparse
import json
import time
from math import cos, radians
from pathlib import Path
from statistics import median

import httpx

DATA = Path(__file__).parents[1] / "app" / "industries" / "real_estate" / "data"
BLOCK = 50  # the demo server takes 100 positions per request: 50 starts and 50 ends
SPREAD_M = 300  # how far the 4 outer points are from an area's centre
MAX_SNAP_M = 1_000  # an area's point further than this from any road is probably wrong


def points_of(area: dict) -> list[dict]:
    lat = SPREAD_M / 111_320
    lng = lat / cos(radians(area["lat"]))
    return [area | {"lat": round(area["lat"] + dy * lat, 5), "lng": round(area["lng"] + dx * lng, 5)}
            for dy, dx in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))]


def table(client: httpx.Client, server: str, starts: list[dict], ends: list[dict]) -> list[list[float]]:
    points = ";".join(f"{a['lng']},{a['lat']}" for a in (*starts, *ends))
    n = len(starts)
    r = client.get(f"{server}/table/v1/driving/{points}", params={
        "annotations": "distance", "sources": ";".join(map(str, range(n))),
        "destinations": ";".join(map(str, range(n, n + len(ends))))})
    r.raise_for_status()
    body = r.json()
    for area, point in zip(starts, body["sources"], strict=True):
        if point["distance"] > MAX_SNAP_M:
            print(f"Warning: {area['name']} ({area['city']}) is {point['distance']:.0f} m from the nearest road.")
    if any(d is None for row in body["distances"] for d in row):
        raise SystemExit("Some areas have no road between them; check their positions.")
    return body["distances"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", default="https://router.project-osrm.org")
    server = parser.parse_args().server.rstrip("/")
    areas = json.loads((DATA / "areas_tn.json").read_text(encoding="utf-8"))["areas"]
    out = {}
    with httpx.Client(timeout=60, headers={"User-Agent": "area-road-distances/1.0"}) as client:
        for city in sorted({a["city"] for a in areas}):
            group = [a for a in areas if a["city"] == city]
            points = [p for a in group for p in points_of(a)]
            per = len(points) // len(group)
            metres: list[list[float]] = [[] for _ in points]
            for i in range(0, len(points), BLOCK):
                for j in range(0, len(points), BLOCK):
                    for k, row in enumerate(table(client, server, points[i:i + BLOCK], points[j:j + BLOCK])):
                        metres[i + k] += row
                    time.sleep(1.2)  # the demo server allows one request a second

            def km(a: int, b: int) -> float:
                trips = [metres[x][y] for s, e in ((a, b), (b, a))
                         for x in range(s * per, s * per + per) for y in range(e * per, e * per + per)]
                return round(median(trips) / 1000, 1)

            out[city] = {"areas": [[a["name"], a["lat"], a["lng"]] for a in group],
                         "km": [[km(i, j) for j in range(i)] for i in range(len(group))]}
            print(f"{city}: {len(group)} areas")
    lines = ",\n".join(
        f'"{c}": {{"areas": {json.dumps(v["areas"], ensure_ascii=False)},\n"km": [\n'
        + ",\n".join(json.dumps(row, separators=(",", ":")) for row in v["km"]) + "]}" for c, v in out.items())
    (DATA / "road_km_tn.json").write_text(
        '{"source": "Road distances in km; row i lists the distances to areas 0 to i-1. © OpenStreetMap contributors, ODbL 1.0; '
        f'routed with OSRM.",\n"cities": {{\n{lines}\n}}}}\n', encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
