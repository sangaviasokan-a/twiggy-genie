"""Dataset seeding tests: completeness, idempotency and malformed input."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select

from app.db.base import SessionLocal
from app.db.models import DatasetIntent, Dish, Restaurant
from app.seed.importer import DatasetImporter


def test_seed_counts(db):
    assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
    assert db.scalar(select(func.count()).select_from(Dish)) == 3000
    assert db.scalar(select(func.count()).select_from(DatasetIntent)) == 40


def test_seed_preserves_fields(db):
    restaurant = db.get(Restaurant, "R001")
    assert restaurant.name == "Chaat Hub 1"
    assert restaurant.city == "Bengaluru"
    assert restaurant.cuisine == "South Indian"
    assert restaurant.lat and restaurant.lng
    assert 1 <= restaurant.price_band <= 4
    assert restaurant.open_hours == "10:00-23:00"

    dish = db.get(Dish, "D0001")
    assert dish.name == "Mysore Masala Dosa"
    assert dish.restaurant_id == "R001"
    assert dish.veg_type == "veg"
    assert dish.price > 0
    assert isinstance(dish.allergens, list)


def test_seed_is_idempotent():
    """Re-running the importer must update, never duplicate."""
    db = SessionLocal()
    try:
        before = (
            db.scalar(select(func.count()).select_from(Restaurant)),
            db.scalar(select(func.count()).select_from(Dish)),
            db.scalar(select(func.count()).select_from(DatasetIntent)),
        )
        report = DatasetImporter().run(db)
        after = (
            db.scalar(select(func.count()).select_from(Restaurant)),
            db.scalar(select(func.count()).select_from(Dish)),
            db.scalar(select(func.count()).select_from(DatasetIntent)),
        )
        assert before == after
        assert report.restaurants_inserted == 0
        assert report.dishes_inserted == 0
        assert report.restaurants_updated == 120
        assert report.dishes_updated == 3000
    finally:
        db.close()


def test_seed_all_intents_imported(db):
    intents = db.scalars(select(DatasetIntent).order_by(DatasetIntent.id)).all()
    assert [i.id for i in intents] == list(range(1, 41))
    first = intents[0]
    assert first.profile["diet"] == "veg"
    assert first.profile["allergens"] == ["peanut"]
    assert first.expect["confirm_before_order"] is True


def test_seed_handles_invalid_records(tmp_path):
    """Malformed rows are skipped and reported, not silently coerced."""
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "restaurants.json").write_text(json.dumps([
        {"id": "R900", "name": "Good Place", "city": "Pune", "cuisine": "Chinese",
         "lat": 18.5, "lng": 73.8, "rating": 4.0, "open_hours": "10:00-23:00",
         "is_open": True, "price_band": 2},
        {"id": "R901", "name": "No Coords", "city": "Pune", "cuisine": "Chinese"},
        {"name": "No Id", "city": "Pune"},
        {"id": "R903", "name": "Bad Coords", "city": "Pune", "lat": 999, "lng": 999},
    ]))
    (dataset / "dishes.json").write_text(json.dumps([
        {"id": "D9001", "restaurant_id": "R900", "name": "Noodles", "veg_type": "veg",
         "jain_friendly": False, "spice_level": 3, "allergens": ["soy"],
         "price": 180, "prep_minutes": 15, "rating": 4.2},
        {"id": "D9002", "restaurant_id": "R999", "name": "Orphan", "veg_type": "veg",
         "price": 100},
        {"id": "D9003", "restaurant_id": "R900", "name": "Bad Price", "veg_type": "veg",
         "price": -5},
    ]))
    (dataset / "intents.json").write_text(json.dumps([]))

    db = SessionLocal()
    try:
        report = DatasetImporter(dataset).run(db)
        reasons = " ".join(s["reason"] for s in report.skipped)
        assert "missing coordinates" in reasons
        assert "coordinates out of range" in reasons
        assert "unknown restaurant_id" in reasons
        assert "invalid price" in reasons
        assert report.restaurants_inserted == 1
        assert report.dishes_inserted == 1
        assert db.get(Dish, "D9001").allergens == ["soy"]
    finally:
        # remove the fixture rows so this test cannot pollute the shared database
        from sqlalchemy import delete
        db.execute(delete(Dish).where(Dish.id.like("D9%") & (Dish.restaurant_id == "R900")))
        db.execute(delete(Restaurant).where(Restaurant.id.like("R9%")))
        db.commit()
        db.close()


def test_seed_marks_data_source(db):
    assert db.get(Restaurant, "R001").data_source == "official_dataset"
    assert db.get(Dish, "D0001").data_source == "official_dataset"


def test_all_restaurants_have_25_dishes(db):
    counts = dict(
        db.execute(
            select(Dish.restaurant_id, func.count()).group_by(Dish.restaurant_id)
        ).all()
    )
    assert len(counts) == 120
    assert set(counts.values()) == {25}
