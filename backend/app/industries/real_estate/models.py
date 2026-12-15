from sqlalchemy import JSON, BigInteger, Boolean, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TenantMixin, TimestampMixin


class Property(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "properties"
    name: Mapped[str] = mapped_column(String(200))
    project: Mapped[str] = mapped_column(String(200), default="")
    property_type: Mapped[str] = mapped_column(String(30))  # apartment | villa | plot
    bhk: Mapped[int | None] = mapped_column(Integer)
    city: Mapped[str] = mapped_column(String(80), index=True)
    locality: Mapped[str] = mapped_column(String(120), index=True)
    price_min: Mapped[int] = mapped_column(BigInteger)  # INR
    price_max: Mapped[int] = mapped_column(BigInteger)
    area_sqft: Mapped[float | None] = mapped_column(Float)
    amenities: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(30), default="available")  # available | sold_out | upcoming
    units_available: Mapped[int] = mapped_column(Integer, default=0)
    possession: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    is_published: Mapped[bool] = mapped_column(Boolean, default=True)


class SalesExecutive(IdMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "sales_executives"
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str] = mapped_column(String(30))
    localities: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Locality(IdMixin, TenantMixin, TimestampMixin, Base):
    """An area callers name, with its position. Includes areas where the business has no projects, so the search
    can tell what is near them."""
    __tablename__ = "localities"
    __table_args__ = (UniqueConstraint("tenant_id", "city", "name", name="uq_localities_tenant_city_name"),)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str] = mapped_column(String(80))
    aliases: Mapped[list] = mapped_column(JSON, default=list)  # other spellings and the Tamil name
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
