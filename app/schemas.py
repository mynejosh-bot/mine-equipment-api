"""Request and response shapes. Kept separate from the database models so the API can change
without a migration and internal columns (like password hashes) never leak out."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import (
    EquipmentStatus,
    EquipmentType,
    FailureCause,
    Role,
    WorkOrderKind,
    WorkOrderStatus,
)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8)
    role: Role


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: Role


class EquipmentCreate(BaseModel):
    fleet_number: str = Field(min_length=1, max_length=20)
    model: str
    type: EquipmentType
    site_area: str
    hour_meter: float = Field(default=0, ge=0)
    service_interval_hours: int = Field(default=250, gt=0)
    last_service_hours: float = Field(default=0, ge=0)
    commissioned_on: date


class EquipmentUpdate(BaseModel):
    model: str | None = None
    site_area: str | None = None
    status: EquipmentStatus | None = None
    service_interval_hours: int | None = Field(default=None, gt=0)


class EquipmentOut(ORM):
    id: int
    fleet_number: str
    model: str
    type: EquipmentType
    site_area: str
    status: EquipmentStatus
    hour_meter: float
    service_interval_hours: int
    last_service_hours: float
    commissioned_on: date


class HourReadingIn(BaseModel):
    reading: float = Field(ge=0)
    recorded_at: datetime | None = None


class HourReadingOut(ORM):
    reading: float
    recorded_at: datetime


class BreakdownIn(BaseModel):
    cause: FailureCause
    description: str = ""
    started_at: datetime | None = None


class BreakdownResolve(BaseModel):
    ended_at: datetime | None = None


class BreakdownOut(ORM):
    id: int
    equipment_id: int
    cause: FailureCause
    description: str
    started_at: datetime
    ended_at: datetime | None


class WorkOrderIn(BaseModel):
    equipment_id: int
    kind: WorkOrderKind
    title: str = Field(min_length=1, max_length=200)
    assigned_to_id: int | None = None
    notes: str = ""


class WorkOrderOut(ORM):
    id: int
    equipment_id: int
    kind: WorkOrderKind
    title: str
    status: WorkOrderStatus
    opened_at: datetime
    closed_at: datetime | None
    hours_at_completion: float | None
    assigned_to_id: int | None
    notes: str


class FuelIn(BaseModel):
    litres: float = Field(gt=0, le=5000)
    logged_at: datetime | None = None


class ServiceDue(BaseModel):
    equipment_id: int
    fleet_number: str
    hour_meter: float
    next_service_at: float
    hours_remaining: float
    state: str  # "overdue" | "due_soon" | "ok"


class Reliability(BaseModel):
    equipment_id: int
    fleet_number: str
    period_start: datetime
    period_end: datetime
    period_hours: float
    downtime_hours: float
    availability_pct: float
    failures: int
    operating_hours: float | None
    mtbf_hours: float | None
    mttr_hours: float | None
    fuel_litres: float
    litres_per_operating_hour: float | None


class FleetSummary(BaseModel):
    total: int
    by_status: dict[str, int]
    overdue_services: int
    open_breakdowns: int
