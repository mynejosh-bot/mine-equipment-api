from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select

from app.auth import DB, CurrentUser, require_roles
from app.models import (
    Breakdown,
    EquipmentStatus,
    Role,
    User,
    WorkOrder,
    WorkOrderKind,
    WorkOrderStatus,
)
from app.routers.equipment import get_equipment_or_404
from app.schemas import BreakdownIn, BreakdownOut, BreakdownResolve, WorkOrderIn, WorkOrderOut
from app.timeutil import to_naive_utc, utcnow

router = APIRouter(tags=["maintenance"])
FieldStaff = Depends(require_roles(Role.admin, Role.supervisor, Role.technician))
Planners = Depends(require_roles(Role.admin, Role.supervisor))


def has_open_breakdown(db: DB, equipment_id: int) -> bool:
    return (
        db.scalar(
            select(Breakdown.id).where(
                Breakdown.equipment_id == equipment_id, Breakdown.ended_at.is_(None)
            )
        )
        is not None
    )


# ---- Breakdowns (unplanned downtime) ------------------------------------------------------


@router.post(
    "/equipment/{equipment_id}/breakdowns",
    response_model=BreakdownOut,
    status_code=201,
)
def report_breakdown(
    equipment_id: int, body: BreakdownIn, db: DB, user: Annotated[User, FieldStaff]
) -> Breakdown:
    eq = get_equipment_or_404(db, equipment_id)
    # One open breakdown per machine. Two overlapping ones would double-count downtime.
    if has_open_breakdown(db, eq.id):
        raise HTTPException(status.HTTP_409_CONFLICT, "This machine already has an open breakdown")
    b = Breakdown(
        equipment_id=eq.id,
        cause=body.cause,
        description=body.description,
        started_at=to_naive_utc(body.started_at) if body.started_at else utcnow(),
        reported_by_id=user.id,
    )
    eq.status = EquipmentStatus.down
    db.add(b)
    db.commit()
    return b


@router.post(
    "/breakdowns/{breakdown_id}/resolve", response_model=BreakdownOut, dependencies=[FieldStaff]
)
def resolve_breakdown(breakdown_id: int, body: BreakdownResolve, db: DB) -> Breakdown:
    b = db.get(Breakdown, breakdown_id)
    if b is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Breakdown not found")
    if b.ended_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Breakdown already resolved")
    ended = to_naive_utc(body.ended_at) if body.ended_at else utcnow()
    if ended < b.started_at:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Cannot end before it started")
    b.ended_at = ended
    b.equipment.status = EquipmentStatus.operating
    db.commit()
    return b


@router.get("/breakdowns", response_model=list[BreakdownOut])
def list_breakdowns(
    db: DB,
    _: CurrentUser,
    open_only: bool = False,
    equipment_id: int | None = None,
    since: datetime | None = None,
) -> list[Breakdown]:
    q = select(Breakdown).order_by(Breakdown.started_at.desc())
    if open_only:
        q = q.where(Breakdown.ended_at.is_(None))
    if equipment_id is not None:
        q = q.where(Breakdown.equipment_id == equipment_id)
    if since is not None:
        # Include breakdowns still open or ending after `since`, not only ones that started
        # after it, so a long repair that began earlier still shows up.
        cutoff = to_naive_utc(since)
        q = q.where((Breakdown.ended_at.is_(None)) | (Breakdown.ended_at >= cutoff))
    return list(db.scalars(q))


# ---- Work orders (planned and corrective maintenance) -------------------------------------


@router.post("/work-orders", response_model=WorkOrderOut, status_code=201, dependencies=[Planners])
def create_work_order(body: WorkOrderIn, db: DB) -> WorkOrder:
    get_equipment_or_404(db, body.equipment_id)
    wo = WorkOrder(**body.model_dump(), opened_at=utcnow())
    db.add(wo)
    db.commit()
    return wo


@router.get("/work-orders", response_model=list[WorkOrderOut])
def list_work_orders(
    db: DB,
    _: CurrentUser,
    status_: Annotated[WorkOrderStatus | None, Query(alias="status")] = None,
    equipment_id: int | None = None,
) -> list[WorkOrder]:
    q = select(WorkOrder).order_by(WorkOrder.opened_at.desc())
    if status_:
        q = q.where(WorkOrder.status == status_)
    if equipment_id is not None:
        q = q.where(WorkOrder.equipment_id == equipment_id)
    return list(db.scalars(q))


def _get_wo(db: DB, wo_id: int) -> WorkOrder:
    wo = db.get(WorkOrder, wo_id)
    if wo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Work order not found")
    return wo


@router.post("/work-orders/{wo_id}/start", response_model=WorkOrderOut, dependencies=[FieldStaff])
def start_work_order(wo_id: int, db: DB) -> WorkOrder:
    wo = _get_wo(db, wo_id)
    if wo.status != WorkOrderStatus.open:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Work order is {wo.status.value}")
    wo.status = WorkOrderStatus.in_progress
    eq = get_equipment_or_404(db, wo.equipment_id)
    # A breakdown outranks planned work: the machine stays "down" until the fault is fixed.
    if eq.status != EquipmentStatus.down:
        eq.status = EquipmentStatus.maintenance
    db.commit()
    return wo


@router.post("/work-orders/{wo_id}/complete", response_model=WorkOrderOut, dependencies=[Planners])
def complete_work_order(wo_id: int, db: DB) -> WorkOrder:
    wo = _get_wo(db, wo_id)
    if wo.status == WorkOrderStatus.done:
        raise HTTPException(status.HTTP_409_CONFLICT, "Work order already completed")
    eq = get_equipment_or_404(db, wo.equipment_id)
    wo.status = WorkOrderStatus.done
    wo.closed_at = utcnow()
    wo.hours_at_completion = eq.hour_meter
    # Completing a preventive service resets the service clock.
    if wo.kind == WorkOrderKind.preventive:
        eq.last_service_hours = eq.hour_meter
    if not has_open_breakdown(db, eq.id):
        eq.status = EquipmentStatus.operating
    db.commit()
    return wo
