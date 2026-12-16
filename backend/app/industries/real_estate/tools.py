import re
from datetime import UTC, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from pydantic import BaseModel, BeforeValidator, Field
from sqlalchemy import func, select

from app.notifications.email import lead_alert
from app.industries.real_estate.models import Property, SalesExecutive
from app.industries.real_estate.places import (
    NEARBY_KM, drives_from, find_area, find_outside, load_areas, resolve_city, road_km,
)
from app.models import Appointment, Lead
from app.tools.common import IdentifyCustomerArgs, identify_customer, normalize_phone
from app.tools.registry import ToolContext, tool

IND = "real_estate"
BUDGET_STRETCH_PCT = 10  # a project starting this far above the caller's budget is still offered, marked over_budget


def _fmt_inr(v: int) -> str:
    if v >= 10_000_000:
        return f"₹{v / 10_000_000:.2f} crore"
    return f"₹{v / 100_000:.1f} lakh"


def _summary(p: Property) -> dict:
    return {"property_id": p.id, "name": p.name, "type": p.property_type, "bhk": p.bhk,
            "locality": p.locality, "city": p.city, "price_range": f"{_fmt_inr(p.price_min)} – {_fmt_inr(p.price_max)}",
            "status": p.status, "units_available": p.units_available}


_UNITS = {"k": 1_000, "thousand": 1_000, "l": 100_000, "lac": 100_000, "lakh": 100_000, "லட்சம்": 100_000,
          "cr": 10_000_000, "crore": 10_000_000, "கோடி": 10_000_000}
_TYPES = {"plot": "plot", "land": "plot", "site": "plot", "villa": "villa", "apartment": "apartment", "flat": "apartment",
          "house": "home", "home": "home"}


def _rupees(v: object) -> object:
    """Budgets as models really send them: 5000000, "50,00,000", "50 lakhs", "1.2 crore", or a bare 50 (lakh)."""
    text = str(v).lower().replace(",", "").replace("₹", "").strip() if v is not None else ""
    if not text:
        return None
    m = re.fullmatch(r"(?:rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*([^\W\d][^\s.]*)?\.?(?:\s*(?:rupees|inr))?", text)
    if not m:
        return v  # pydantic reports it, so the model can correct itself
    amount, unit = float(m[1]), m[2] or ""
    if unit not in ("", "rupees", "inr"):
        scale = _UNITS.get(unit) or _UNITS.get(unit.removesuffix("s"))
        return round(amount * scale) if scale else v
    return round(amount * 100_000 if amount < 1_000 else amount) or None  # no home costs under a thousand rupees


def _bedrooms(v: object) -> object:
    m = re.fullmatch(r"\s*(\d+)\s*(?:bhk|bed\w*)?\s*", str(v).lower())
    return int(m[1]) if m else v or None


def _property_type(said: str | None) -> str | None:
    """The stored type for what was said ("2 flats", "house plot"); "home" means anything but a plot."""
    words = {w.removesuffix("s") for w in (said or "").lower().split()}
    if not words or words & {"any", "property", "propertie"}:
        return None
    return next((kind for word, kind in _TYPES.items() if word in words), said)


Rupees = Annotated[int | None, BeforeValidator(_rupees)]


class SearchPropertiesArgs(BaseModel):
    city: str | None = None
    locality: str | None = Field(default=None, description="Area, town or address the caller wants or wants to be near, as "
                                                           "they said it. Never a phone number or a person's name.")
    property_type: str | None = Field(default=None, description="apartment | villa | plot. Leave out unless the caller said.")
    bhk: Annotated[int | None, BeforeValidator(_bedrooms)] = None
    max_budget_inr: Rupees = Field(default=None, description="Upper budget in rupees, e.g. 5000000 for 'under 50 lakh'")
    min_budget_inr: Rupees = Field(default=None, description="Lowest price in rupees, only if the caller gave one "
                                                             "('above 50 lakh'). Never for 'under 50 lakh'.")


def _offer(p: Property, max_budget: int | None) -> dict:
    """A search result, saying so when it starts above the caller's budget."""
    out = _summary(p)
    if max_budget and p.price_min > max_budget:
        out["over_budget"] = f"starts {_fmt_inr(p.price_min - max_budget)} above the caller's budget"
    return out


@tool("search_properties",
      "Search available properties by city, locality, type, BHK and budget. If the locality has none, the result lists "
      "the closest available ones under 'nearby' with their distance and, if known, driving time. If nothing matches, "
      "'closest' lists the best alternatives and how they differ.",
      SearchPropertiesArgs, industry=IND)
async def search_properties(ctx: ToolContext, a: SearchPropertiesArgs) -> dict:
    said = (a.locality or "").lower().strip()
    areas = await load_areas(ctx.db, ctx.tenant_id) if said or a.city else []
    stock = (await ctx.db.execute(select(Property).where(
        Property.tenant_id == ctx.tenant_id, Property.is_published.is_(True)).order_by(Property.price_min))).scalars().all()
    city_of = {p.id: (resolve_city(p.city) or "").lower() for p in stock}  # "Kovai" is stored by some businesses
    cities = {*city_of.values(), *(x.city.lower() for x in areas)}
    city = resolve_city(a.city)
    if said and (resolve_city(said) or "").lower() in cities:
        city, said = resolve_city(said), ""  # the model put the city in the area field
    elif city and not said and city.lower() not in cities and find_area(city, areas):
        city, said = None, city.lower()  # ...or the area in the city field
    asked = find_area(said, areas, city)
    if asked:
        city = asked.city  # the area decides the city, so a wrong city from the model doesn't hide it
    kind = _property_type(a.property_type)
    bhk = None if kind == "plot" else a.bhk
    low = None if a.min_budget_inr == a.max_budget_inr else a.min_budget_inr  # both the same means "around" or "under"

    def mismatches(p: Property) -> list[str]:
        out = []
        if kind and (p.property_type == "plot" if kind == "home" else p.property_type != kind):
            out.append(f"it is a {p.property_type}" if p.property_type != "apartment" else "it is an apartment")
        if bhk and p.bhk != bhk:
            out.append(f"it has {p.bhk} BHK, not {bhk}" if p.bhk else f"it isn't a {bhk} BHK home")
        if a.max_budget_inr and p.price_min > a.max_budget_inr * (100 + BUDGET_STRETCH_PCT) // 100:
            out.append(f"it starts {_fmt_inr(p.price_min - a.max_budget_inr)} above the budget")
        if low and p.price_max < low:
            out.append(f"it costs at most {_fmt_inr(p.price_max)}")
        return out

    in_city = [p for p in stock if not city or city_of[p.id] == city.lower()]
    rows = [p for p in in_city if not mismatches(p)]
    ctx.state.collected.update({k: v for k, v in a.model_dump().items() if v is not None})

    area_of = {p.id: find_area(p.locality, areas, p.city) for p in rows} if said else {}
    here = [p for p in rows if said in p.locality.lower() or (asked and area_of[p.id] is asked)]
    free = [p for p in here if p.status != "sold_out"][:5]
    out = {"ok": True, "count": len(free), "properties": [_offer(p, a.max_budget_inr) for p in free]}
    if sold_out := [p.name for p in here if p.status == "sold_out"]:
        out["sold_out"] = sold_out[:3]
    if free:
        return out
    if not said:
        close = sorted((p for p in in_city if p.status != "sold_out"), key=lambda p: (len(mismatches(p)), p.price_min))
        # A sold-out exact match leaves real mismatches only, so every entry here says how it differs.
        out["closest"] = [_summary(p) | {"differs": "; ".join(mismatches(p))} for p in close[:3]]
        out["say"] = ("Nothing matches exactly. Say so, then offer the closest ones and say how each differs."
                      if close else "There are no available properties in that city. Ask about another city, or offer a "
                                    "call back.")
        return out

    out["nearby"] = []
    outside = False
    if not asked:
        home = {city.lower()} if city else set(city_of.values())
        asked = await find_outside(a.locality or a.city or "", [x for x in areas if x.city.lower() in home])
        outside = asked is not None
    if not asked:
        out["say"] = (f"'{a.locality or a.city}' isn't a known area, so don't guess what is near it. Check the "
                      "area name with the caller, or ask which other area suits them.")
        return out
    options = [(p, area) for p in rows if p.status != "sold_out" and (area := area_of[p.id]) and area is not asked]
    drives = await drives_from(asked, [area for _, area in options])
    # Listed areas keep their own measured distance: it is an average of many trips, Mapbox's is one point to one point.
    near = sorted(((drives[area.id][0] if outside and area.id in drives else road_km(asked, area), p, area)
                   for p, area in options), key=lambda x: (x[0], x[1].price_min))
    for km, p, area in [x for x in near if x[0] <= NEARBY_KM][:3]:
        offer = _offer(p, a.max_budget_inr) | {"distance": f"about {max(1, round(km))} km from {asked.name}"}
        if area.id in drives:
            offer["drive"] = f"about {drives[area.id][1]} minutes by car, without traffic"
        out["nearby"].append(offer)
    out["say"] = (f"Nothing suitable is available in {asked.name}. Say so, then offer the nearby projects with their "
                  "distance." if out["nearby"] else
                  f"Nothing suitable is available in or near {asked.name}. Ask which other area suits the caller, or "
                  "offer a call back.")
    if outside:
        out["say"] = f"The place was understood as '{asked.name}'; name it, so the caller can correct it. " + out["say"]
    if outside or drives:  # Mapbox doesn't allow storing its results, so the tool log leaves them out
        drop = {"drive", "distance"} if outside else {"drive"}
        ctx.logged_result = {k: v for k, v in out.items() if k != "say"} | {
            "nearby": [{k: v for k, v in n.items() if k not in drop} for n in out["nearby"]],
            "not_logged": "Place and travel details came from Mapbox, which doesn't allow storing them."}
    return out


class PropertyIdArgs(BaseModel):
    property_id: str = Field(description="The property_id returned by search_properties.")


async def _get(ctx: ToolContext, pid: str) -> Property | None:
    # Only published properties, the same ones search_properties offers: an unpublished listing stays private.
    p = (await ctx.db.execute(select(Property).where(
        Property.tenant_id == ctx.tenant_id, Property.is_published.is_(True), Property.id == pid))).scalar_one_or_none()
    if p or not pid.strip():
        return p
    # LLMs sometimes pass the property name instead of the id; accept an unambiguous name match.
    matches = (await ctx.db.execute(select(Property).where(
        Property.tenant_id == ctx.tenant_id, Property.is_published.is_(True),
        func.lower(Property.name).contains(pid.lower().strip())))).scalars().all()
    return matches[0] if len(matches) == 1 else None


@tool("get_property_details", "Get full specifications, amenities and possession date of a property.",
      PropertyIdArgs, industry=IND)
async def get_property_details(ctx: ToolContext, a: PropertyIdArgs) -> dict:
    p = await _get(ctx, a.property_id)
    if not p:
        return {"ok": False, "error": "Property not found. Use the exact property_id from search_properties."}
    return {"ok": True, **_summary(p), "project": p.project, "area_sqft": p.area_sqft,
            "amenities": p.amenities, "possession": p.possession, "description": p.description}


@tool("check_property_availability", "Check if units are currently available in a property.",
      PropertyIdArgs, industry=IND)
async def check_property_availability(ctx: ToolContext, a: PropertyIdArgs) -> dict:
    p = await _get(ctx, a.property_id)
    if not p:
        return {"ok": False, "error": "Property not found. Use the exact property_id from search_properties."}
    return {"ok": True, "property_id": p.id, "name": p.name, "status": p.status, "units_available": p.units_available}


@tool("get_pricing", "Get the current price range of a property.", PropertyIdArgs, industry=IND)
async def get_pricing(ctx: ToolContext, a: PropertyIdArgs) -> dict:
    p = await _get(ctx, a.property_id)
    if not p:
        return {"ok": False, "error": "Property not found. Use the exact property_id from search_properties."}
    return {"ok": True, "property_id": p.id, "name": p.name, "price_min_inr": p.price_min, "price_max_inr": p.price_max,
            "price_range": f"{_fmt_inr(p.price_min)} – {_fmt_inr(p.price_max)}",
            "note": "Final price depends on unit, floor and offers; the sales team confirms."}


async def _pick_executive(ctx: ToolContext, locality: str) -> SalesExecutive | None:
    execs = (await ctx.db.execute(select(SalesExecutive).where(
        SalesExecutive.tenant_id == ctx.tenant_id, SalesExecutive.is_active.is_(True)))).scalars().all()
    if not execs:
        return None
    matching = [e for e in execs if locality.lower() in [x.lower() for x in e.localities]] or execs
    # least-loaded among matching
    loads = {}
    for e in matching:
        loads[e.id] = (await ctx.db.execute(select(func.count()).select_from(Lead).where(
            Lead.tenant_id == ctx.tenant_id, Lead.assigned_to == e.name))).scalar_one()
    return min(matching, key=lambda e: loads[e.id])


class SiteVisitArgs(BaseModel):
    property_id: str
    date: str = Field(description="YYYY-MM-DD")
    time: str = Field(description="HH:MM 24-hour, between 09:00 and 18:00")
    name: str
    phone: str
    confirmed: bool = Field(default=False, description="True only after the caller explicitly confirmed the details.")


@tool("schedule_site_visit", "Book a site visit for a property and assign a sales executive. Requires confirmation.",
      SiteVisitArgs, industry=IND, requires_confirmation=True, is_write=True)
async def schedule_site_visit(ctx: ToolContext, a: SiteVisitArgs) -> dict:
    p = await _get(ctx, a.property_id)
    if not p:
        return {"ok": False, "error": "Property not found. Use the exact property_id from search_properties."}
    phone = normalize_phone(a.phone)
    if len(phone) != 10:
        return {"ok": False, "error": "Need a valid 10-digit mobile number."}
    try:
        tz = ZoneInfo(ctx.business_timezone)
        d = datetime.strptime(a.date, "%Y-%m-%d").date()
        t = datetime.strptime(a.time, "%H:%M").time()
    except ValueError:
        return {"ok": False, "error": "Date must be YYYY-MM-DD and time HH:MM."}
    starts = datetime.combine(d, t, tzinfo=tz)
    if starts < datetime.now(tz):
        return {"ok": False, "error": "That time is in the past."}
    if not (time(9) <= t <= time(18)):
        return {"ok": False, "error": "Site visits are between 9 AM and 6 PM."}
    if not ctx.state.customer_id:
        await identify_customer(ctx, IdentifyCustomerArgs(phone=phone, name=a.name))
    exe = await _pick_executive(ctx, p.locality)
    appt = Appointment(tenant_id=ctx.tenant_id, customer_id=ctx.state.customer_id, conversation_id=ctx.conversation_id,
                       kind="site_visit", resource_type="property", resource_id=p.id, starts_at=starts.astimezone(UTC),
                       ends_at=(starts + timedelta(hours=1)).astimezone(UTC), contact_name=a.name, contact_phone=phone,
                       notes=f"Sales executive: {exe.name if exe else 'unassigned'}")
    ctx.db.add(appt)
    await ctx.db.flush()
    ctx.db.add(Lead(tenant_id=ctx.tenant_id, customer_id=ctx.state.customer_id, conversation_id=ctx.conversation_id,
                    name=a.name, phone=phone, interest=f"Site visit: {p.name}", status="qualified",
                    location_preference=p.locality, assigned_to=exe.name if exe else None,
                    details={"property_id": p.id, "appointment_id": appt.id}))
    await ctx.db.commit()
    lead_alert(ctx.tenant_id, name=a.name, phone=phone,
               interest=f"Site visit: {p.name}, {starts.strftime('%a %d %b, %I:%M %p')}")
    return {"ok": True, "appointment_id": appt.id, "property": p.name, "when": starts.strftime("%A %d %B, %I:%M %p"),
            "sales_executive": exe.name if exe else None}


class AssignArgs(BaseModel):
    locality: str
    lead_id: str | None = None


@tool("assign_sales_executive", "Find the sales executive responsible for a locality (optionally assign a lead).",
      AssignArgs, industry=IND, is_write=True)
async def assign_sales_executive(ctx: ToolContext, a: AssignArgs) -> dict:
    exe = await _pick_executive(ctx, a.locality)
    if not exe:
        return {"ok": False, "error": "No sales executive configured."}
    if a.lead_id:
        # Only a lead captured in this conversation: the model must not reassign the business's other leads.
        lead = (await ctx.db.execute(select(Lead).where(
            Lead.tenant_id == ctx.tenant_id, Lead.conversation_id == ctx.conversation_id,
            Lead.id == a.lead_id))).scalar_one_or_none()
        if lead:
            lead.assigned_to = exe.name
            await ctx.db.commit()
    return {"ok": True, "sales_executive": exe.name}


TOOLS = ["search_properties", "get_property_details", "check_property_availability", "get_pricing",
         "schedule_site_visit", "assign_sales_executive"]
