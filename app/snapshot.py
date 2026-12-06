"""Record API responses for the dashboard's offline demo mode.

    uv run python -m app.snapshot ../mine-ops-dashboard/data/snapshot.json

Seeds a throwaway in-memory database, logs in as the demo supervisor, calls every GET the
dashboard makes and saves {url: response}. The dashboard's demo mode reads this file instead
of calling the API, so the hosted demo runs without a database, using the same parsing code.
"""

import json
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import seed as seeder
from app.db import Base, get_db
from app.main import app
from app.timeutil import utcnow

PERIOD_DAYS = 30


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def main(out: Path) -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    seeder.seed(session, random.Random(2026))
    app.dependency_overrides[get_db] = lambda: session
    client = TestClient(app)

    token = client.post(
        "/auth/token", data={"username": "supervisor@demo-mine.cd", "password": "demo1234"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    as_of = utcnow().replace(minute=0, second=0, microsecond=0)
    start, end = iso(as_of - timedelta(days=PERIOD_DAYS)), iso(as_of)
    period = f"start={start}&end={end}"

    urls = [
        "/fleet/summary",
        "/equipment",
        "/maintenance/due?include_ok=true",
        f"/fleet/reliability?{period}",
        f"/breakdowns?since={start}",
        "/work-orders?status=open",
        "/work-orders?status=in_progress",
    ]
    for eq in client.get("/equipment", headers=headers).json():
        eid = eq["id"]
        urls += [
            f"/equipment/{eid}",
            f"/equipment/{eid}/reliability?{period}",
            f"/equipment/{eid}/hour-readings?start={start}",
            f"/breakdowns?equipment_id={eid}&since={start}",
            f"/work-orders?equipment_id={eid}",
        ]

    responses = {}
    for url in urls:
        r = client.get(url, headers=headers)
        r.raise_for_status()
        responses[url] = r.json()

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"as_of": end, "period_days": PERIOD_DAYS, "responses": responses}))
    print(f"Wrote {len(responses)} responses to {out} (as of {end})")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "snapshot.json"))
