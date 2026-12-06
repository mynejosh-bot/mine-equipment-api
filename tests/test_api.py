from collections.abc import Callable

from fastapi.testclient import TestClient

from app.models import Role

Auth = Callable[[Role], dict[str, str]]


def test_login_rejects_wrong_password_with_generic_message(
    client: TestClient, make_user: Callable[[Role], object]
) -> None:
    make_user(Role.technician)
    r = client.post("/auth/token", data={"username": "technician@mine.test", "password": "nope"})
    assert r.status_code == 401
    r2 = client.post("/auth/token", data={"username": "ghost@mine.test", "password": "nope"})
    assert r2.json() == r.json()  # same message: can't probe which emails exist


def test_requests_without_a_token_are_rejected(client: TestClient) -> None:
    assert client.get("/equipment").status_code == 401


def test_technician_cannot_add_equipment(client: TestClient, auth: Auth) -> None:
    r = client.post(
        "/equipment",
        headers=auth(Role.technician),
        json={
            "fleet_number": "EX-01",
            "model": "Komatsu PC2000",
            "type": "excavator",
            "site_area": "Pit A",
            "commissioned_on": "2023-01-01",
        },
    )
    assert r.status_code == 403


def test_hour_meter_cannot_go_backwards(client: TestClient, auth: Auth, truck: dict) -> None:
    tech = auth(Role.technician)
    url = f"/equipment/{truck['id']}/hour-readings"
    assert client.post(url, headers=tech, json={"reading": 1010}).status_code == 201
    r = client.post(url, headers=tech, json={"reading": 1005})
    assert r.status_code == 409


def test_breakdown_lifecycle_and_single_open_breakdown(
    client: TestClient, auth: Auth, truck: dict
) -> None:
    tech = auth(Role.technician)
    url = f"/equipment/{truck['id']}/breakdowns"
    r = client.post(url, headers=tech, json={"cause": "hydraulic", "description": "Hose burst"})
    assert r.status_code == 201
    bid = r.json()["id"]
    eq = client.get(f"/equipment/{truck['id']}", headers=tech).json()
    assert eq["status"] == "down"

    # A second open breakdown on the same machine would double-count downtime.
    assert client.post(url, headers=tech, json={"cause": "engine"}).status_code == 409

    assert client.post(f"/breakdowns/{bid}/resolve", headers=tech, json={}).status_code == 200
    eq = client.get(f"/equipment/{truck['id']}", headers=tech).json()
    assert eq["status"] == "operating"
    assert client.post(f"/breakdowns/{bid}/resolve", headers=tech, json={}).status_code == 409


def test_completing_preventive_service_resets_the_service_clock(
    client: TestClient, auth: Auth, truck: dict
) -> None:
    sup = auth(Role.supervisor)
    tech = auth(Role.technician)
    client.post(f"/equipment/{truck['id']}/hour-readings", headers=tech, json={"reading": 1240})
    due = client.get("/maintenance/due", headers=sup).json()
    assert [d["state"] for d in due] == ["due_soon"]

    wo = client.post(
        "/work-orders",
        headers=sup,
        json={"equipment_id": truck["id"], "kind": "preventive", "title": "250h service"},
    ).json()
    client.post(f"/work-orders/{wo['id']}/start", headers=tech)
    assert client.get(f"/equipment/{truck['id']}", headers=sup).json()["status"] == "maintenance"

    done = client.post(f"/work-orders/{wo['id']}/complete", headers=sup).json()
    assert done["hours_at_completion"] == 1240
    eq = client.get(f"/equipment/{truck['id']}", headers=sup).json()
    assert eq["last_service_hours"] == 1240
    assert eq["status"] == "operating"
    assert client.get("/maintenance/due", headers=sup).json() == []


def test_technician_cannot_close_work_orders(client: TestClient, auth: Auth, truck: dict) -> None:
    sup = auth(Role.supervisor)
    wo = client.post(
        "/work-orders",
        headers=sup,
        json={"equipment_id": truck["id"], "kind": "corrective", "title": "Replace mirror"},
    ).json()
    r = client.post(f"/work-orders/{wo['id']}/complete", headers=auth(Role.technician))
    assert r.status_code == 403


def test_reliability_endpoint_matches_hand_calculation(
    client: TestClient, auth: Auth, truck: dict
) -> None:
    tech = auth(Role.technician)
    eid = truck["id"]
    # Day of 2026-01-10 (24h): meter goes 1000 -> 1018, one 3h breakdown, 400 L of fuel.
    client.post(
        f"/equipment/{eid}/hour-readings",
        headers=tech,
        json={"reading": 1000, "recorded_at": "2026-01-10T00:00:00Z"},
    )
    client.post(
        f"/equipment/{eid}/hour-readings",
        headers=tech,
        json={"reading": 1018, "recorded_at": "2026-01-10T23:00:00Z"},
    )
    b = client.post(
        f"/equipment/{eid}/breakdowns",
        headers=tech,
        json={"cause": "tyres", "started_at": "2026-01-10T10:00:00Z"},
    ).json()
    client.post(
        f"/breakdowns/{b['id']}/resolve", headers=tech, json={"ended_at": "2026-01-10T13:00:00Z"}
    )
    client.post(
        f"/equipment/{eid}/fuel",
        headers=tech,
        json={"litres": 400, "logged_at": "2026-01-10T12:00:00Z"},
    )

    r = client.get(
        f"/equipment/{eid}/reliability",
        headers=tech,
        params={"start": "2026-01-10T00:00:00Z", "end": "2026-01-11T00:00:00Z"},
    ).json()
    assert r["period_hours"] == 24
    assert r["downtime_hours"] == 3
    assert r["availability_pct"] == 87.5  # 21 / 24
    assert r["failures"] == 1
    assert r["operating_hours"] == 18
    assert r["mtbf_hours"] == 18
    assert r["mttr_hours"] == 3
    assert r["litres_per_operating_hour"] == 22.2  # 400 / 18


def test_fleet_reliability_lists_worst_availability_first(
    client: TestClient, auth: Auth, truck: dict
) -> None:
    admin = truck["_admin"]
    tech = auth(Role.technician)
    second = client.post(
        "/equipment",
        headers=admin,
        json={
            "fleet_number": "HT-02",
            "model": "CAT 777G",
            "type": "haul_truck",
            "site_area": "Pit A",
            "commissioned_on": "2024-03-01",
        },
    ).json()
    # HT-02 is down for 12 of the 24 hours; HT-01 never breaks.
    b = client.post(
        f"/equipment/{second['id']}/breakdowns",
        headers=tech,
        json={"cause": "engine", "started_at": "2026-01-10T06:00:00Z"},
    ).json()
    client.post(
        f"/breakdowns/{b['id']}/resolve", headers=tech, json={"ended_at": "2026-01-10T18:00:00Z"}
    )

    rows = client.get(
        "/fleet/reliability",
        headers=tech,
        params={"start": "2026-01-10T00:00:00Z", "end": "2026-01-11T00:00:00Z"},
    ).json()
    assert [(r["fleet_number"], r["availability_pct"]) for r in rows] == [
        ("HT-02", 50.0),
        ("HT-01", 100.0),
    ]


def test_hour_reading_history_and_list_filters(client: TestClient, auth: Auth, truck: dict) -> None:
    tech = auth(Role.technician)
    sup = auth(Role.supervisor)
    eid = truck["id"]
    for i, reading in enumerate([1005, 1012, 1020]):
        client.post(
            f"/equipment/{eid}/hour-readings",
            headers=tech,
            json={"reading": reading, "recorded_at": f"2026-01-1{i}T06:00:00Z"},
        )
    history = client.get(
        f"/equipment/{eid}/hour-readings", headers=tech, params={"start": "2026-01-11T00:00:00Z"}
    ).json()
    assert [h["reading"] for h in history] == [1012, 1020]

    client.post(
        "/work-orders",
        headers=sup,
        json={"equipment_id": eid, "kind": "corrective", "title": "Fix lights"},
    )
    assert len(client.get("/work-orders", headers=sup, params={"status": "open"}).json()) == 1
    assert client.get("/work-orders", headers=sup, params={"status": "done"}).json() == []
    assert client.get("/breakdowns", headers=sup, params={"equipment_id": eid}).json() == []
