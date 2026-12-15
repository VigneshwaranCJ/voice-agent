"""Fill a real-estate business's `localities` table with the shipped Coimbatore and Chennai areas.

Run: uv run python -m app.seed_areas --tenant sunrise-realty [--city Coimbatore]
Safe to run again: it only adds areas the business doesn't have yet.
"""

import argparse
import asyncio
import sys

from sqlalchemy import select

from app.core.database import SessionLocal
from app.industries.real_estate.models import Property
from app.industries.real_estate.places import add_starter_areas, find_area, load_areas
from app.models import Tenant


async def main(slug: str, cities: list[str] | None) -> int:
    async with SessionLocal() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == slug))).scalar_one_or_none()
        if not tenant or tenant.industry != "real_estate":
            print(f"No real-estate business with the slug '{slug}'.")
            return 1
        added = await add_starter_areas(db, tenant.id, cities)
        await db.commit()
        areas = await load_areas(db, tenant.id)
        print(f"Added {added} areas; {tenant.name} now has {len(areas)}.")
        places = (await db.execute(select(Property.locality, Property.city).where(
            Property.tenant_id == tenant.id).distinct())).all()
        for locality, city in places:
            if not find_area(locality, areas, city):
                print(f"Warning: '{locality}' ({city}) has projects but isn't in the list, so they can't be offered as nearby.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Add the shipped areas to a real-estate business.")
    parser.add_argument("--tenant", required=True, help="the business's slug")
    parser.add_argument("--city", action="append", help="only this city; repeat for more")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.tenant, args.city)))
