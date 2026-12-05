"""Database tables.

Timestamps are stored as naive UTC everywhere. SQLite has no timezone type, and mixing aware
and naive datetimes is a classic source of bugs, so the rule is simple: the app only ever
creates datetimes with `utcnow()` and the API documents that all times are UTC.
"""

import enum
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Enum, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Role(enum.StrEnum):
    admin = "admin"  # manages users and the equipment register
    supervisor = "supervisor"  # plans and closes work orders
    technician = "technician"  # logs hours, fuel and breakdowns from the field


class EquipmentType(enum.StrEnum):
    haul_truck = "haul_truck"
    excavator = "excavator"
    wheel_loader = "wheel_loader"
    drill_rig = "drill_rig"
    dozer = "dozer"
    grader = "grader"
    light_vehicle = "light_vehicle"


class EquipmentStatus(enum.StrEnum):
    operating = "operating"
    standby = "standby"
    down = "down"  # unplanned: an open breakdown
    maintenance = "maintenance"  # planned: a work order in progress


class WorkOrderKind(enum.StrEnum):
    preventive = "preventive"
    corrective = "corrective"


class WorkOrderStatus(enum.StrEnum):
    open = "open"
    in_progress = "in_progress"
    done = "done"


class FailureCause(enum.StrEnum):
    engine = "engine"
    hydraulic = "hydraulic"
    electrical = "electrical"
    tyres = "tyres"
    structural = "structural"
    other = "other"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False))


class Equipment(Base):
    __tablename__ = "equipment"

    id: Mapped[int] = mapped_column(primary_key=True)
    fleet_number: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    model: Mapped[str] = mapped_column(String(80))
    type: Mapped[EquipmentType] = mapped_column(Enum(EquipmentType, native_enum=False))
    site_area: Mapped[str] = mapped_column(String(60))
    status: Mapped[EquipmentStatus] = mapped_column(
        Enum(EquipmentStatus, native_enum=False), default=EquipmentStatus.operating
    )
    hour_meter: Mapped[float] = mapped_column(Float, default=0.0)
    service_interval_hours: Mapped[int] = mapped_column(Integer, default=250)
    last_service_hours: Mapped[float] = mapped_column(Float, default=0.0)
    commissioned_on: Mapped[date] = mapped_column(Date)

    breakdowns: Mapped[list["Breakdown"]] = relationship(back_populates="equipment")


class HourReading(Base):
    """A reading of the machine's hour meter. Operating hours in a period are the
    difference between readings, which is how mines actually measure utilisation."""

    __tablename__ = "hour_readings"

    id: Mapped[int] = mapped_column(primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    reading: Mapped[float] = mapped_column(Float)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class Breakdown(Base):
    __tablename__ = "breakdowns"

    id: Mapped[int] = mapped_column(primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    cause: Mapped[FailureCause] = mapped_column(Enum(FailureCause, native_enum=False))
    description: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reported_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    equipment: Mapped[Equipment] = relationship(back_populates="breakdowns")


class WorkOrder(Base):
    __tablename__ = "work_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    kind: Mapped[WorkOrderKind] = mapped_column(Enum(WorkOrderKind, native_enum=False))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[WorkOrderStatus] = mapped_column(
        Enum(WorkOrderStatus, native_enum=False), default=WorkOrderStatus.open
    )
    opened_at: Mapped[datetime] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    hours_at_completion: Mapped[float | None] = mapped_column(Float, nullable=True)
    assigned_to_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")


class FuelLog(Base):
    __tablename__ = "fuel_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    litres: Mapped[float] = mapped_column(Float)
    logged_at: Mapped[datetime] = mapped_column(DateTime, index=True)
