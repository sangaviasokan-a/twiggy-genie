"""Deterministic delivery ETA.

ETA = max(prep_minutes of the cart) + base handling + travel time, where travel
time is derived from the great-circle distance between the restaurant's real
lat/lng (from the dataset) and the user's delivery address.

No random jitter: the same inputs always produce the same ETA, which is what
the automated evaluation needs.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone, timedelta

from app.core.config import settings

EARTH_RADIUS_KM = 6371.0088

# Approximate city centres. Used only when a user has no address coordinates,
# so the ETA can still be computed against a real restaurant location.
CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "bangalore": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "new delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

SUPPORTED_CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]

IST = timezone(timedelta(hours=5, minutes=30))


def city_centroid(city: str) -> tuple[float, float]:
    return CITY_CENTROIDS.get((city or "").strip().lower(), CITY_CENTROIDS["bengaluru"])


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return round(2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, a))), 2)


def travel_minutes(distance_km: float) -> int:
    if settings.delivery_speed_kmph <= 0:
        return 0
    return int(math.ceil(distance_km / settings.delivery_speed_kmph * 60))


def estimate_eta_minutes(prep_minutes: int, distance_km: float) -> int:
    prep = prep_minutes if prep_minutes and prep_minutes > 0 else settings.default_prep_minutes
    total = prep + settings.delivery_base_minutes + travel_minutes(distance_km)
    return int(math.ceil(total))


def eta_breakdown(
    restaurant_lat: float,
    restaurant_lng: float,
    prep_minutes: int,
    dest_lat: float | None = None,
    dest_lng: float | None = None,
) -> dict:
    if dest_lat is None or dest_lng is None:
        dest_lat, dest_lng = CITY_CENTROIDS["bengaluru"]
    distance = haversine_km(restaurant_lat, restaurant_lng, dest_lat, dest_lng)
    prep = prep_minutes if prep_minutes and prep_minutes > 0 else settings.default_prep_minutes
    travel = travel_minutes(distance)
    return {
        "distance_km": distance,
        "prep_minutes": prep,
        "travel_minutes": travel,
        "base_minutes": settings.delivery_base_minutes,
        "eta_minutes": int(math.ceil(prep + settings.delivery_base_minutes + travel)),
    }


def now_ist() -> datetime:
    return datetime.now(IST)


def parse_open_hours(window: str) -> tuple[int, int] | None:
    """"10:00-23:00" -> (600, 1380) minutes from midnight. Handles overnight
    windows such as "18:00-02:00"."""
    try:
        start_s, end_s = window.split("-")
        sh, sm = (int(x) for x in start_s.strip().split(":"))
        eh, em = (int(x) for x in end_s.strip().split(":"))
        return sh * 60 + sm, eh * 60 + em
    except (ValueError, AttributeError):
        return None


def is_within_open_hours(window: str, at: datetime | None = None) -> bool:
    parsed = parse_open_hours(window or "")
    if parsed is None:
        return True  # unknown hours are not used to block an order
    start, end = parsed
    at = at or now_ist()
    minutes = at.hour * 60 + at.minute
    if start == end:
        return True
    if start < end:
        return start <= minutes < end
    # overnight window, e.g. 18:00-02:00
    return minutes >= start or minutes < end
