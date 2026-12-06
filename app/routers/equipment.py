from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import metrics
from app.auth import DB, CurrentUser, require_roles
from app.models import (
    Breakdown,
    Equipment,
    EquipmentStatus,
    EquipmentType,
    FuelLog,
    HourReading,
    Role,
)
from app.schemas import (
    EquipmentCreate,
    EquipmentOut,
    EquipmentUpdate,
    FleetSummary,
    FuelIn,
    HourReadingIn,
    HourReadingOut,
    Reliability,
    ServiceDue,
)
from app.timeutil import to_naive_utc, utcnow

router = APIRouter(tags=["equipment"])
FieldStaff = Depends(require_roles(Role.admin, Role.supervisor, Role.technician))


def get_equipment_or_404(db: DB, equipment_id: int) -> Equipment:
    eq = db.get(Equipment, equipment_id)
    if eq is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Equipment not found")
    return eq


@router.get("/equipment", response_model=list[EquipmentOut])
def list_equipment(
    db: DB,
    _: CurrentUser,
    status_: Annotated[EquipmentStatus | None, Query(alias="status")] = None,
    type_: Annotated[EquipmentType | None, Query(alias="type")] = None,
    site_area: str | None = None,
) -> list[Equipment]:
    q = select(Equipment).order_by(Equipment.fleet_number)
    if status_:
        q = q.where(Equipment.status == status_)
    if type_:
        q = q.where(Equipment.type == type_)
    if site_area:
        q = q.where(Equipment.site_area == site_area)
    return list(db.scalars(q))


@router.post(
    "/equipment",
    response_model=EquipmentOut,
    status_code=201,
    dependencies=[Depends(require_roles(Role.admin))],
)
def create_equipment(body: EquipmentCreate, db: DB) -> Equipment:
    if db.scalar(select(Equipment).where(Equipment.fleet_number == body.fleet_number)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Fleet number already in use")
    eq = Equipment(**body.model_dump())
    db.add(eq)
    db.commit()
    return eq


@router.get("/equipment/{equipment_id}", response_model=EquipmentOut)
def get_equipment(equipment_id: int, db: DB, _: CurrentUser) -> Equipment:
    return get_equipment_or_404(db, equipment_id)


@router.patch(
    "/equipment/{equipment_id}",
    response_model=EquipmentOut,
    dependencies=[Depends(require_roles(Role.admin, Role.supervisor))],
)
def update_equipment(equipment_id: int, body: EquipmentUpdate, db: DB) -> Equipment:
    eq = get_equipment_or_404(db, equipment_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(eq, field, value)
    db.commit()
    return eq


@router.post("/equipment/{equipment_id}/hour-readings", status_code=201, dependencies=[FieldStaff])
def add_hour_reading(equipment_id: int, body: HourReadingIn, db: DB) -> dict[str, float]:
    eq = get_equipment_or_404(db, equipment_id)
    # Hour meters only go forward. A lower reading is a typo or a swapped meter, and
    # accepting it would silently corrupt MTBF and service-due numbers.
    if body.reading < eq.hour_meter:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Reading {body.reading} is below the current meter ({eq.hour_meter})",
        )
    at = to_naive_utc(body.recorded_at) if body.recorded_at else utcnow()
    if at > utcnow():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Reading is in the future")
    db.add(HourReading(equipment_id=eq.id, reading=body.reading, recorded_at=at))
    eq.hour_meter = body.reading
    db.commit()
    return {"hour_meter": eq.hour_meter}


@router.post("/equipment/{equipment_id}/fuel", status_code=201, dependencies=[FieldStaff])
def log_fuel(equipment_id: int, body: FuelIn, db: DB) -> dict[str, float]:
    eq = get_equipment_or_404(db, equipment_id)
    at = to_naive_utc(body.logged_at) if body.logged_at else utcnow()
    db.add(FuelLog(equipment_id=eq.id, litres=body.litres, logged_at=at))
    db.commit()
    return {"litres": body.litres}


def parse_period(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    start, end = to_naive_utc(start), to_naive_utc(end)
    if end <= start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "end must be after start")
    return start, end


def compute_reliability(db: Session, eq: Equipment, start: datetime, end: datetime) -> Reliability:
    # Any breakdown that overlaps the period, including ones that started before it.
    rows = db.scalars(
        select(Breakdown).where(
            Breakdown.equipment_id == eq.id,
            Breakdown.started_at < end,
            (Breakdown.ended_at.is_(None)) | (Breakdown.ended_at > start),
        )
    ).all()
    intervals = [metrics.Interval(b.started_at, b.ended_at) for b in rows]
    failures = sum(1 for b in rows if start <= b.started_at < end)
    closed = [iv for iv in intervals if iv.end is not None]

    readings = db.scalars(
        select(HourReading.reading).where(
            HourReading.equipment_id == eq.id,
            HourReading.recorded_at >= start,
            HourReading.recorded_at <= end,
        )
    ).all()
    operating = metrics.operating_hours(readings)
    fuel = (
        db.scalar(
            select(func.coalesce(func.sum(FuelLog.litres), 0.0)).where(
                FuelLog.equipment_id == eq.id, FuelLog.logged_at >= start, FuelLog.logged_at <= end
            )
        )
        or 0.0
    )

    period = metrics.hours((end - start).total_seconds())
    down = metrics.downtime_hours(intervals, start, end)
    return Reliability(
        equipment_id=eq.id,
        fleet_number=eq.fleet_number,
        period_start=start,
        period_end=end,
        period_hours=round(period, 2),
        downtime_hours=round(down, 2),
        availability_pct=metrics.availability_pct(period, down),
        failures=failures,
        operating_hours=operating,
        mtbf_hours=metrics.mtbf(operating, failures),
        mttr_hours=metrics.mttr(closed),
        fuel_litres=round(float(fuel), 1),
        litres_per_operating_hour=round(float(fuel) / operating, 1) if operating else None,
    )


@router.get("/equipment/{equipment_id}/reliability", response_model=Reliability)
def reliability(
    equipment_id: int, start: datetime, end: datetime, db: DB, _: CurrentUser
) -> Reliability:
    eq = get_equipment_or_404(db, equipment_id)
    return compute_reliability(db, eq, *parse_period(start, end))


@router.get("/fleet/reliability", response_model=list[Reliability])
def fleet_reliability(start: datetime, end: datetime, db: DB, _: CurrentUser) -> list[Reliability]:
    """Every machine's reliability for one period, worst availability first."""
    period = parse_period(start, end)
    fleet = db.scalars(select(Equipment).order_by(Equipment.fleet_number))
    rows = [compute_reliability(db, eq, *period) for eq in fleet]
    return sorted(rows, key=lambda r: r.availability_pct)


@router.get("/equipment/{equipment_id}/hour-readings", response_model=list[HourReadingOut])
def list_hour_readings(
    equipment_id: int,
    db: DB,
    _: CurrentUser,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[HourReading]:
    eq = get_equipment_or_404(db, equipment_id)
    q = select(HourReading).where(HourReading.equipment_id == eq.id)
    if start:
        q = q.where(HourReading.recorded_at >= to_naive_utc(start))
    if end:
        q = q.where(HourReading.recorded_at <= to_naive_utc(end))
    return list(db.scalars(q.order_by(HourReading.recorded_at)))


@router.get("/maintenance/due", response_model=list[ServiceDue])
def services_due(db: DB, _: CurrentUser, include_ok: bool = False) -> list[ServiceDue]:
    out = []
    for eq in db.scalars(select(Equipment)):
        remaining, state = metrics.service_state(
            eq.hour_meter, eq.last_service_hours, eq.service_interval_hours
        )
        if state != "ok" or include_ok:
            out.append(
                ServiceDue(
                    equipment_id=eq.id,
                    fleet_number=eq.fleet_number,
                    hour_meter=eq.hour_meter,
                    next_service_at=eq.last_service_hours + eq.service_interval_hours,
                    hours_remaining=remaining,
                    state=state,
                )
            )
    return sorted(out, key=lambda s: s.hours_remaining)


@router.get("/fleet/summary", response_model=FleetSummary)
def fleet_summary(db: DB, _: CurrentUser) -> FleetSummary:
    fleet = list(db.scalars(select(Equipment)))
    by_status = {s.value: 0 for s in EquipmentStatus}
    overdue = 0
    for eq in fleet:
        by_status[eq.status.value] += 1
        if (
            metrics.service_state(eq.hour_meter, eq.last_service_hours, eq.service_interval_hours)[
                1
            ]
            == "overdue"
        ):
            overdue += 1
    open_breakdowns = (
        db.scalar(select(func.count()).select_from(Breakdown).where(Breakdown.ended_at.is_(None)))
        or 0
    )
    return FleetSummary(
        total=len(fleet),
        by_status=by_status,
        overdue_services=overdue,
        open_breakdowns=open_breakdowns,
    )
