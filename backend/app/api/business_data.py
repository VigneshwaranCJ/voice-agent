"""Business data the agents read (industry tables). Tenant-scoped CRUD for the dashboard."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DB, Principal, audit, tenant_admin_scope, tenant_scope
from app.core.timeutil import as_utc
from app.industries.healthcare.models import Department, Doctor, DoctorSlot
from app.industries.real_estate.models import Property, SalesExecutive

router = APIRouter(prefix="/data", tags=["business-data"])


class PropertyIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    project: str = Field(default="", max_length=200)
    property_type: str = Field(pattern=r"^(apartment|villa|plot)$")
    bhk: int | None = Field(default=None, ge=1, le=20)
    city: str = Field(min_length=1, max_length=80)
    locality: str = Field(min_length=1, max_length=120)
    price_min: int = Field(gt=0)
    price_max: int = Field(gt=0)
    area_sqft: float | None = Field(default=None, gt=0)
    amenities: list[str] = []
    # Search compares against these exact values, so a typo such as "sold out" would keep the property on offer.
    status: str = Field(default="available", pattern=r"^(available|sold_out|upcoming)$")
    units_available: int = Field(default=0, ge=0)
    possession: str = Field(default="", max_length=80)
    description: str = ""

    @model_validator(mode="after")
    def _price_order(self):
        if self.price_max < self.price_min:
            raise ValueError("price_max must be at least price_min")
        return self


def _row(obj, fields: list[str]) -> dict:
    return {f: getattr(obj, f) for f in ["id", *fields]}


PROP_FIELDS = list(PropertyIn.model_fields)


@router.get("/properties")
async def list_properties(p: Principal = Depends(tenant_scope), db: AsyncSession = DB):
    rows = (await db.execute(select(Property).where(Property.tenant_id == p.tenant_id).order_by(Property.city))).scalars().all()
    return [_row(r, PROP_FIELDS) for r in rows]


@router.post("/properties", status_code=201)
async def create_property(body: PropertyIn, request: Request, p: Principal = Depends(tenant_admin_scope),
                          db: AsyncSession = DB):
    prop = Property(tenant_id=p.tenant_id, **body.model_dump())
    db.add(prop)
    await db.flush()
    await audit(db, request, p, "create", "property", prop.id, name=prop.name)
    await db.commit()
    return _row(prop, PROP_FIELDS)


@router.put("/properties/{pid}")
async def update_property(pid: str, body: PropertyIn, request: Request, p: Principal = Depends(tenant_admin_scope),
                          db: AsyncSession = DB):
    prop = (await db.execute(select(Property).where(Property.tenant_id == p.tenant_id, Property.id == pid))).scalar_one_or_none()
    if not prop:
        raise HTTPException(404, "Property not found")
    for k, v in body.model_dump().items():
        setattr(prop, k, v)
    await audit(db, request, p, "update", "property", prop.id, status=prop.status, units_available=prop.units_available)
    await db.commit()
    return _row(prop, PROP_FIELDS)


@router.get("/sales-executives")
async def list_execs(p: Principal = Depends(tenant_scope), db: AsyncSession = DB):
    rows = (await db.execute(select(SalesExecutive).where(SalesExecutive.tenant_id == p.tenant_id))).scalars().all()
    return [_row(r, ["name", "phone", "localities", "is_active"]) for r in rows]


@router.get("/departments")
async def list_departments(p: Principal = Depends(tenant_scope), db: AsyncSession = DB):
    rows = (await db.execute(select(Department).where(Department.tenant_id == p.tenant_id))).scalars().all()
    return [_row(r, ["name", "description", "location", "phone"]) for r in rows]


class DoctorIn(BaseModel):
    name: str
    department_id: str
    specialization: str
    qualifications: str = ""
    languages: list[str] = []
    consultation_fee: int = 0


@router.get("/doctors")
async def list_doctors(p: Principal = Depends(tenant_scope), db: AsyncSession = DB):
    rows = (await db.execute(select(Doctor).where(Doctor.tenant_id == p.tenant_id))).unique().scalars().all()
    out = []
    now = datetime.now(UTC)
    for d in rows:
        free = len((await db.execute(select(DoctorSlot.id).where(
            DoctorSlot.tenant_id == p.tenant_id, DoctorSlot.doctor_id == d.id, DoctorSlot.is_booked.is_(False),
            DoctorSlot.starts_at >= now))).all())
        out.append({**_row(d, ["name", "specialization", "qualifications", "languages", "consultation_fee"]),
                    "department": d.department.name if d.department else None, "free_slots": free})
    return out


@router.post("/doctors", status_code=201)
async def create_doctor(body: DoctorIn, p: Principal = Depends(tenant_admin_scope), db: AsyncSession = DB):
    dept = (await db.execute(select(Department).where(Department.tenant_id == p.tenant_id,
                                                      Department.id == body.department_id))).scalar_one_or_none()
    if not dept:
        raise HTTPException(422, "Unknown department")
    d = Doctor(tenant_id=p.tenant_id, **body.model_dump())
    db.add(d)
    await db.commit()
    return {"id": d.id}


class SlotGenIn(BaseModel):
    days: int = Field(default=7, ge=1, le=60)
    start_hour: int = Field(default=10, ge=0, le=23)
    end_hour: int = Field(default=17, ge=1, le=24)
    minutes: int = Field(default=20, ge=5, le=120)
    timezone: str = "Asia/Kolkata"

    @model_validator(mode="after")
    def _check(self):
        if self.end_hour <= self.start_hour:
            raise ValueError("end_hour must be after start_hour")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"Unknown timezone {self.timezone!r}") from None
        return self


@router.post("/doctors/{doctor_id}/slots/generate")
async def generate_slots(doctor_id: str, body: SlotGenIn, p: Principal = Depends(tenant_admin_scope),
                         db: AsyncSession = DB):
    d = (await db.execute(select(Doctor).where(Doctor.tenant_id == p.tenant_id, Doctor.id == doctor_id))).unique().scalar_one_or_none()
    if not d:
        raise HTTPException(404, "Doctor not found")
    existing = (await db.execute(select(DoctorSlot.starts_at).where(
        DoctorSlot.tenant_id == p.tenant_id, DoctorSlot.doctor_id == d.id,
        DoctorSlot.starts_at >= datetime.now(UTC) - timedelta(days=1)))).scalars().all()
    n = add_slots(db, p.tenant_id, d.id, body.days, body.start_hour, body.end_hour, body.minutes, body.timezone,
                  existing=existing)
    await db.commit()
    return {"created": n}


def add_slots(db: AsyncSession, tenant_id: str, doctor_id: str, days: int, start_hour: int, end_hour: int,
              minutes: int, tz: str = "Asia/Kolkata", skip_sunday: bool = True, existing=()) -> int:
    """Add free slots for the next `days` days. Times already in `existing` (UTC starts) are skipped, so generating
    again doesn't create duplicate slots. Returns how many were added."""
    zone = ZoneInfo(tz)
    today = datetime.now(zone).date()
    taken = {as_utc(t).replace(microsecond=0) for t in existing}
    n = 0
    for i in range(days):
        day = today + timedelta(days=i)
        if skip_sunday and day.weekday() == 6:
            continue
        midnight = datetime(day.year, day.month, day.day, tzinfo=zone)
        # Offsets from midnight, so end_hour=24 means the end of the day (24 % 24 would be midnight, i.e. no slots).
        t, end = midnight + timedelta(hours=start_hour), midnight + timedelta(hours=end_hour)
        while t + timedelta(minutes=minutes) <= end:
            starts = t.astimezone(UTC)
            if starts not in taken:
                db.add(DoctorSlot(tenant_id=tenant_id, doctor_id=doctor_id, starts_at=starts,
                                  ends_at=(t + timedelta(minutes=minutes)).astimezone(UTC)))
                n += 1
            t += timedelta(minutes=minutes)
    return n
