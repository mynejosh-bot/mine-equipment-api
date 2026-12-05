"""Fill the database with a fictional open-pit copper-cobalt mine and 90 days of history.

Run:  uv run python -m app.seed

Deterministic (fixed random seed) so screenshots and demo numbers are reproducible.
Demo logins (password for all: demo1234):
  admin@demo-mine.cd   supervisor@demo-mine.cd   technician@demo-mine.cd
"""

import random
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.auth import hash_password
from app.db import Base, SessionLocal, engine
from app.models import (
    Breakdown,
    Equipment,
    EquipmentStatus,
    EquipmentType,
    FailureCause,
    FuelLog,
    HourReading,
    Role,
    User,
    WorkOrder,
    WorkOrderKind,
    WorkOrderStatus,
)
from app.timeutil import utcnow

DAYS = 90

# (fleet prefix, model, type, count, service interval h, avg hours/day, litres/h, failures/1000h)
FLEET = [
    ("HT", "CAT 777G", EquipmentType.haul_truck, 6, 250, 17, 55, 6),
    ("EX", "Komatsu PC2000-11", EquipmentType.excavator, 2, 250, 18, 95, 5),
    ("WL", "CAT 988K", EquipmentType.wheel_loader, 2, 250, 15, 45, 4),
    ("DR", "Epiroc SmartROC D65", EquipmentType.drill_rig, 2, 500, 14, 30, 7),
    ("DZ", "CAT D9", EquipmentType.dozer, 2, 250, 12, 50, 4),
    ("GR", "CAT 16M3", EquipmentType.grader, 1, 500, 10, 25, 3),
    ("LV", "Toyota Land Cruiser 79", EquipmentType.light_vehicle, 3, 500, 8, 8, 2),
]
AREAS = {
    EquipmentType.haul_truck: "Pit A haul road",
    EquipmentType.excavator: "Pit A",
    EquipmentType.wheel_loader: "ROM pad",
    EquipmentType.drill_rig: "Pit B bench",
    EquipmentType.dozer: "Waste dump",
    EquipmentType.grader: "Haul roads",
    EquipmentType.light_vehicle: "Site services",
}
CAUSE_WEIGHTS = {
    FailureCause.hydraulic: 30,
    FailureCause.tyres: 25,
    FailureCause.engine: 15,
    FailureCause.electrical: 15,
    FailureCause.structural: 5,
    FailureCause.other: 10,
}


def seed(db: Session, rng: random.Random) -> None:
    for role in Role:
        db.add(
            User(
                email=f"{role.value}@demo-mine.cd",
                full_name=f"Demo {role.value.title()}",
                hashed_password=hash_password("demo1234"),
                role=role,
            )
        )

    now = utcnow().replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(days=DAYS)
    causes, weights = list(CAUSE_WEIGHTS), list(CAUSE_WEIGHTS.values())

    for prefix, model, kind, count, interval, per_day, lph, fail_rate in FLEET:
        for n in range(1, count + 1):
            meter = float(rng.randint(4_000, 22_000))
            eq = Equipment(
                fleet_number=f"{prefix}-{n:02d}",
                model=model,
                type=kind,
                site_area=AREAS[kind],
                hour_meter=meter,
                service_interval_hours=interval,
                last_service_hours=meter - rng.randint(0, interval - 1),
                commissioned_on=date(rng.randint(2016, 2024), rng.randint(1, 12), 1),
            )
            db.add(eq)
            db.flush()

            for day in range(DAYS):
                ts = start + timedelta(days=day, hours=6)
                worked = max(0.0, rng.gauss(per_day, 2.5))
                broke = rng.random() < fail_rate * worked / 1000
                if broke:
                    worked *= rng.uniform(0.2, 0.7)
                    b_start = ts + timedelta(hours=rng.uniform(1, 10))
                    repair = rng.uniform(1.5, 30)
                    db.add(
                        Breakdown(
                            equipment_id=eq.id,
                            cause=rng.choices(causes, weights)[0],
                            started_at=b_start,
                            ended_at=b_start + timedelta(hours=repair),
                        )
                    )
                meter = round(meter + worked, 1)
                db.add(HourReading(equipment_id=eq.id, reading=meter, recorded_at=ts))
                if worked > 0:
                    litres = round(worked * lph * rng.uniform(0.9, 1.1), 1)
                    db.add(FuelLog(equipment_id=eq.id, litres=litres, logged_at=ts))
                if meter - eq.last_service_hours >= interval:
                    eq.last_service_hours = meter
                    db.add(
                        WorkOrder(
                            equipment_id=eq.id,
                            kind=WorkOrderKind.preventive,
                            title=f"{interval}h service",
                            status=WorkOrderStatus.done,
                            opened_at=ts,
                            closed_at=ts + timedelta(hours=6),
                            hours_at_completion=meter,
                        )
                    )
            eq.hour_meter = meter

    # Leave a few live problems so the dashboard has something to show.
    db.flush()
    trucks = db.query(Equipment).filter(Equipment.type == EquipmentType.haul_truck).all()
    down = trucks[1]
    down.status = EquipmentStatus.down
    db.add(
        Breakdown(
            equipment_id=down.id,
            cause=FailureCause.hydraulic,
            description="Hoist cylinder leaking, tray won't lift",
            started_at=now - timedelta(hours=5),
        )
    )
    overdue = trucks[3]
    overdue.last_service_hours = overdue.hour_meter - overdue.service_interval_hours - 12
    in_service = trucks[4]
    in_service.status = EquipmentStatus.maintenance
    db.add(
        WorkOrder(
            equipment_id=in_service.id,
            kind=WorkOrderKind.corrective,
            title="Replace front-left tyre",
            status=WorkOrderStatus.in_progress,
            opened_at=now - timedelta(hours=3),
        )
    )
    db.commit()


def main() -> None:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db, random.Random(2026))
        print(f"Seeded {db.query(Equipment).count()} machines and {DAYS} days of history.")


if __name__ == "__main__":
    main()
