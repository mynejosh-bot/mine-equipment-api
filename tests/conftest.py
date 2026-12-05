import os
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import hash_password
from app.db import Base, get_db
from app.main import app
from app.models import Role, User

# CI also runs the suite against real Postgres by setting TEST_DATABASE_URL.
TEST_DB = os.getenv("TEST_DATABASE_URL", "sqlite://")


@pytest.fixture
def db_session() -> Iterator[Session]:
    if TEST_DB.startswith("sqlite"):
        engine = create_engine(
            TEST_DB, connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
    else:
        engine = create_engine(TEST_DB)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def client(db_session: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(db_session: Session) -> Callable[[Role], User]:
    def _make(role: Role) -> User:
        user = User(
            email=f"{role.value}@mine.test",
            full_name=role.value.title(),
            hashed_password=hash_password("password123"),
            role=role,
        )
        db_session.add(user)
        db_session.commit()
        return user

    return _make


@pytest.fixture
def auth(client: TestClient, make_user: Callable[[Role], User]) -> Callable[[Role], dict[str, str]]:
    """Return Authorization headers for a fresh user with the given role."""

    def _auth(role: Role) -> dict[str, str]:
        user = make_user(role)
        r = client.post("/auth/token", data={"username": user.email, "password": "password123"})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    return _auth


@pytest.fixture
def truck(client: TestClient, auth: Callable[[Role], dict[str, str]]) -> dict[str, object]:
    admin = auth(Role.admin)
    r = client.post(
        "/equipment",
        headers=admin,
        json={
            "fleet_number": "HT-01",
            "model": "CAT 777G",
            "type": "haul_truck",
            "site_area": "Pit A",
            "hour_meter": 1000,
            "service_interval_hours": 250,
            "last_service_hours": 1000,
            "commissioned_on": "2024-03-01",
        },
    )
    assert r.status_code == 201, r.text
    body: dict[str, object] = r.json()
    body["_admin"] = admin
    return body
