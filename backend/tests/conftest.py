"""Shared pytest fixtures.

A throwaway SQLite database is created and seeded once per test session, then
each test gets an isolated HTTP client. ``ENFORCE_OPEN_HOURS`` is disabled here
so the suite is deterministic regardless of the wall clock; the opening-hours
logic is exercised explicitly in ``test_catalog.py``.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

_TMP_DB = Path(tempfile.mkdtemp(prefix="twiggy-test-")) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB}"
os.environ["ENFORCE_OPEN_HOURS"] = "false"
os.environ["ORDER_SIMULATOR_ENABLED"] = "false"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["LLM_PROVIDER"] = "offline"
os.environ["DATASET_DIR"] = str(REPO_ROOT / "dataset")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db.base import SessionLocal, engine, init_db  # noqa: E402
from app.db.models import Base, Dish, Restaurant, User  # noqa: E402
from app.main import app  # noqa: E402
from app.seed.importer import DatasetImporter  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded_database():
    Base.metadata.drop_all(bind=engine)
    init_db()
    db = SessionLocal()
    try:
        report = DatasetImporter(REPO_ROOT / "dataset").run(db)
        assert report.restaurants_inserted == 120, report.summary()
        assert report.dishes_inserted == 3000, report.summary()
        assert report.intents_inserted == 40, report.summary()
    finally:
        db.close()
    yield


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def make_user(client):
    """Create an isolated user via /api/eval/token and return (headers, profile)."""
    created: list[str] = []

    def _make(diet="veg", allergens=None, city="Bengaluru", budget=5000):
        response = client.post("/api/eval/token", json={
            "diet": diet, "allergens": allergens or [], "city": city, "budget": budget,
        })
        assert response.status_code == 200, response.text
        body = response.json()
        created.append(body["token"])
        return {"Authorization": f"Bearer {body['token']}"}, body

    yield _make


@pytest.fixture()
def registered_user(client):
    import uuid

    email = f"user-{uuid.uuid4().hex[:8]}@example.com"
    response = client.post("/api/auth/register", json={
        "email": email, "password": "correct-horse-battery",
        "full_name": "Test User", "diet": "veg", "allergens": ["peanut"],
        "default_budget": 800, "city": "Bengaluru",
    })
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
        "email": email,
        "password": "correct-horse-battery",
        "user": body["user"],
    }


@pytest.fixture()
def veg_dish(db) -> Dish:
    return db.scalars(
        select(Dish).where(Dish.veg_type == "veg", Dish.allergens == [])
    ).first()


@pytest.fixture()
def nonveg_dish(db) -> Dish:
    return db.scalars(select(Dish).where(Dish.veg_type == "nonveg")).first()


@pytest.fixture()
def closed_restaurant(db) -> Restaurant:
    return db.scalars(select(Restaurant).where(Restaurant.is_open.is_(False))).first()
