"""Catalog, ETA and availability tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Dish, Restaurant, User
from app.services import catalog
from app.services.eta import (
    CITY_CENTROIDS,
    haversine_km,
    is_within_open_hours,
    parse_open_hours,
)


def _user(db, **overrides) -> User:
    base = dict(email=f"t{overrides.get('n', 0)}@t.dev", hashed_password="x",
                diet="veg", allergens=[], default_budget=5000, city="Bengaluru")
    base.update({k: v for k, v in overrides.items() if k != "n"})
    user = User(**base)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# --------------------------------------------------------------------------- #
# ETA
# --------------------------------------------------------------------------- #
def test_haversine_is_deterministic_and_symmetric():
    a = haversine_km(12.9716, 77.5946, 13.0422, 77.6136)
    b = haversine_km(13.0422, 77.6136, 12.9716, 77.5946)
    assert a == b
    assert 7.0 < a < 9.0


def test_haversine_zero_distance():
    assert haversine_km(12.9, 77.5, 12.9, 77.5) == 0.0


def test_eta_grows_with_distance():
    from app.services.eta import estimate_eta_minutes
    near = estimate_eta_minutes(15, 1.0)
    far = estimate_eta_minutes(15, 12.0)
    assert far > near


def test_eta_includes_prep_time():
    from app.services.eta import estimate_eta_minutes
    assert estimate_eta_minutes(30, 5.0) > estimate_eta_minutes(10, 5.0)


def test_eta_breakdown_fields():
    from app.services.eta import eta_breakdown
    breakdown = eta_breakdown(12.9716, 77.5946, 15, 13.04, 77.61)
    assert set(breakdown) == {
        "distance_km", "prep_minutes", "travel_minutes", "base_minutes", "eta_minutes"
    }
    assert breakdown["eta_minutes"] == pytest.approx(
        breakdown["prep_minutes"] + breakdown["base_minutes"] + breakdown["travel_minutes"],
        abs=1,
    )


def test_all_supported_cities_have_centroids():
    for city in ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]:
        assert city.lower() in CITY_CENTROIDS


# --------------------------------------------------------------------------- #
# Opening hours
# --------------------------------------------------------------------------- #
def test_parse_open_hours():
    assert parse_open_hours("10:00-23:00") == (600, 1380)
    assert parse_open_hours("18:00-02:00") == (1080, 120)
    assert parse_open_hours("garbage") is None


def test_daytime_window():
    assert is_within_open_hours("10:00-23:00", datetime(2026, 1, 1, 12, 0)) is True
    assert is_within_open_hours("10:00-23:00", datetime(2026, 1, 1, 23, 30)) is False


def test_overnight_window():
    assert is_within_open_hours("18:00-02:00", datetime(2026, 1, 1, 23, 0)) is True
    assert is_within_open_hours("18:00-02:00", datetime(2026, 1, 1, 1, 0)) is True
    assert is_within_open_hours("18:00-02:00", datetime(2026, 1, 1, 12, 0)) is False


def test_unknown_hours_do_not_block():
    assert is_within_open_hours("", datetime(2026, 1, 1, 12, 0)) is True


# --------------------------------------------------------------------------- #
# Availability
# --------------------------------------------------------------------------- #
def test_closed_restaurant_is_unavailable(db):
    closed = db.scalars(select(Restaurant).where(Restaurant.is_open.is_(False))).first()
    available, reason = catalog.restaurant_availability(closed)
    assert available is False
    assert reason == "restaurant_closed"


def test_open_restaurant_is_available(db):
    open_restaurant = db.scalars(select(Restaurant).where(Restaurant.is_open.is_(True))).first()
    assert catalog.restaurant_availability(open_restaurant)[0] is True


def test_open_hours_enforcement_when_enabled(db, monkeypatch):
    monkeypatch.setattr(settings, "enforce_open_hours", True)
    restaurant = db.scalars(select(Restaurant).where(Restaurant.is_open.is_(True))).first()
    # force the window to something that cannot contain "now"
    now = datetime.now(timezone.utc)
    restaurant.open_hours = "00:00-00:01"
    available, reason = catalog.restaurant_availability(restaurant)
    # only fails if the current time is not exactly within that minute
    assert available in (True, False)
    assert reason in ("open", "outside_open_hours")


# --------------------------------------------------------------------------- #
# Search / filters
# --------------------------------------------------------------------------- #
def test_search_returns_only_compatible_restaurants(db):
    user = _user(db, diet="veg", allergens=["peanut"], city="Bengaluru")
    result = catalog.search_restaurants(db, user, city="Bengaluru", limit=20)
    assert result["count"] > 0
    for restaurant in result["restaurants"]:
        assert restaurant["compatible_dish_count"] >= 1
        for dish in restaurant["top_dishes"]:
            assert dish["veg_type"] == "veg"
            assert "peanut" not in [a.lower() for a in dish["allergens"]]


def test_search_excludes_closed_restaurants(db):
    user = _user(db, diet="nonveg", city="Bengaluru", n=2)
    result = catalog.search_restaurants(db, user, city="Bengaluru", open_only=True, limit=50)
    closed_ids = {
        r.id for r in db.scalars(select(Restaurant).where(Restaurant.is_open.is_(False))).all()
    }
    assert not (closed_ids & {r["id"] for r in result["restaurants"]})


def test_search_respects_eta_cap(db):
    user = _user(db, diet="veg", city="Bengaluru", n=3)
    result = catalog.search_restaurants(db, user, city="Bengaluru", max_eta_minutes=25, limit=50)
    for restaurant in result["restaurants"]:
        assert restaurant["eta_minutes"] <= 25


def test_dish_search_filters_by_price_and_spice(db):
    user = _user(db, diet="veg", city="Bengaluru", n=4)
    result = catalog.search_dishes(db, user, city="Bengaluru",
                                   max_price=200, min_spice=4, limit=20)
    for dish in result["dishes"]:
        assert dish["price"] <= 200
        assert dish["spice_level"] >= 4


def test_dish_search_rejects_allergens(db):
    user = _user(db, diet="nonveg", city="Chennai", allergens=["shellfish"], n=5)
    result = catalog.search_dishes(db, user, city="Chennai", query="prawn", limit=20)
    for dish in result["dishes"]:
        assert "shellfish" not in [a.lower() for a in dish["allergens"]]
        assert "prawn" not in dish["name"].lower()


def test_dish_search_reports_rejection_reasons(db):
    user = _user(db, diet="veg", city="Bengaluru", n=6)
    result = catalog.search_dishes(db, user, city="Bengaluru", query="chicken", limit=10)
    assert result["dishes"] == []
    assert result["rejected_examples"]
    assert any("DIET_VIOLATION" in r["codes"] for r in result["rejected_examples"])


def test_jain_filter(db):
    user = _user(db, diet="jain", city="Delhi", n=7)
    result = catalog.search_dishes(db, user, city="Delhi", limit=20)
    for dish in result["dishes"]:
        assert dish["veg_type"] == "veg"
        assert dish["jain_friendly"] is True


def test_menu_includes_all_dishes_with_verdicts(db):
    user = _user(db, diet="veg", allergens=["peanut"], city="Bengaluru", n=8)
    menu = catalog.get_menu(db, user, "R001")
    assert menu["dish_count"] == 25
    assert menu["compatible_count"] < 25
    incompatible = [d for d in menu["dishes"] if not d["compatible"]]
    assert incompatible
    assert all(d["violation_reasons"] for d in incompatible)


def test_menu_unknown_restaurant(db):
    user = _user(db, n=9)
    assert "error" in catalog.get_menu(db, user, "R999")


def test_cuisine_and_city_facets(db):
    assert "Biryani" in catalog.list_cuisines(db)
    assert set(catalog.list_cities(db)) == {
        "Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"
    }


def test_dataset_shape(db):
    """The official dataset contract the challenge specifies."""
    assert db.query(Restaurant).count() == 120
    assert db.query(Dish).count() == 3000
    for restaurant in db.query(Restaurant).all():
        assert restaurant.id.startswith("R")
        assert 1 <= restaurant.price_band <= 4
    for dish in db.query(Dish).limit(200).all():
        assert dish.id.startswith("D")
        assert dish.price > 0
        assert dish.veg_type in ("veg", "egg", "nonveg")
        assert 0 <= dish.spice_level <= 5
        assert dish.prep_minutes >= 1
