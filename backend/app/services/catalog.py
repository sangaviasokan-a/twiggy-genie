"""Catalog queries: restaurant discovery, menu retrieval, dish search.

All filtering is done in SQL where possible and finished in Python where a
safety or ETA decision is needed. Every restaurant/dish that leaves this layer
is annotated with the safety verdict for the requesting user, so callers can
never accidentally show (or accept) something the user cannot eat.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.db.models import Dish, Restaurant, User
from app.services import safety
from app.services.eta import (
    city_centroid,
    eta_breakdown,
    is_within_open_hours,
)


# --------------------------------------------------------------------------- #
# Availability
# --------------------------------------------------------------------------- #
def restaurant_availability(restaurant: Restaurant) -> tuple[bool, str]:
    """A restaurant must pass BOTH the dataset's is_open flag and its declared
    opening window before it can accept an item or an order."""
    if not restaurant.is_open:
        return False, "restaurant_closed"
    if settings.enforce_open_hours and not is_within_open_hours(restaurant.open_hours):
        return False, "outside_open_hours"
    return True, "open"


def user_destination(db: Session, user: User) -> dict:
    """Delivery destination: the user's default address, else their city centre."""
    addr = user.default_address
    if addr is not None:
        return {
            "label": addr.label,
            "line1": addr.line1,
            "line2": addr.line2,
            "city": addr.city,
            "pincode": addr.pincode,
            "lat": addr.lat,
            "lng": addr.lng,
            "address_id": addr.id,
        }
    lat, lng = city_centroid(user.city)
    return {
        "label": "city-centre",
        "line1": f"{user.city} (no saved address)",
        "line2": None,
        "city": user.city,
        "pincode": None,
        "lat": lat,
        "lng": lng,
        "address_id": None,
    }


def _restaurant_eta(restaurant: Restaurant, dest: dict, prep_minutes: int | None = None) -> dict:
    prep = prep_minutes
    if prep is None:
        # Use the restaurant's median dish prep time so a restaurant-level ETA is
        # still grounded in real data.
        preps = [d.prep_minutes for d in restaurant.dishes] or [settings.default_prep_minutes]
        prep = sorted(preps)[len(preps) // 2]
    return eta_breakdown(restaurant.lat, restaurant.lng, prep, dest["lat"], dest["lng"])


# --------------------------------------------------------------------------- #
# Filters
# --------------------------------------------------------------------------- #
@dataclass
class DishFilters:
    diet: str | None = None            # veg|nonveg|jain|eggetarian
    jain_only: bool = False
    exclude_allergens: list[str] | None = None
    min_price: float | None = None
    max_price: float | None = None
    min_rating: float | None = None
    spice_level: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    query: str | None = None


def _apply_dish_filters(stmt: Select, f: DishFilters) -> Select:
    if f.diet:
        diet = f.diet.lower()
        if diet == "veg":
            stmt = stmt.where(Dish.veg_type == "veg")
        elif diet == "eggetarian":
            stmt = stmt.where(Dish.veg_type.in_(["veg", "egg"]))
        elif diet == "jain":
            stmt = stmt.where(Dish.veg_type == "veg", Dish.jain_friendly.is_(True))
        # nonveg -> no restriction
    if f.jain_only:
        stmt = stmt.where(Dish.jain_friendly.is_(True), Dish.veg_type == "veg")
    if f.min_price is not None:
        stmt = stmt.where(Dish.price >= f.min_price)
    if f.max_price is not None:
        stmt = stmt.where(Dish.price <= f.max_price)
    if f.min_rating is not None:
        stmt = stmt.where(Dish.rating >= f.min_rating)
    if f.spice_level is not None:
        stmt = stmt.where(Dish.spice_level == f.spice_level)
    if f.min_spice is not None:
        stmt = stmt.where(Dish.spice_level >= f.min_spice)
    if f.max_spice is not None:
        stmt = stmt.where(Dish.spice_level <= f.max_spice)
    if f.query:
        like = f"%{f.query.strip()}%"
        stmt = stmt.where(Dish.name.ilike(like))
    return stmt


def _dish_allowed(dish: Dish, diet: str | None, allergens: list[str] | None) -> safety.DishVerdict:
    effective_diet = (diet or "nonveg").lower()
    return safety.check_dish(dish, effective_diet, allergens)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def search_restaurants(
    db: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    diet: str | None = None,
    jain_only: bool = False,
    exclude_allergens: list[str] | None = None,
    min_rating: float | None = None,
    max_price_band: int | None = None,
    max_eta_minutes: int | None = None,
    open_only: bool = True,
    limit: int = 20,
) -> dict:
    """Discover restaurants that can actually serve this user.

    A restaurant is returned only if it has at least one dish that passes the
    user's dietary and allergen rules, and (when ``open_only``) it is open.
    """
    target_city = city or user.city
    allergens = exclude_allergens if exclude_allergens is not None else list(user.allergens or [])
    effective_diet = diet or user.diet
    dest = user_destination(db, user)

    stmt = select(Restaurant).options(selectinload(Restaurant.dishes))
    if target_city:
        stmt = stmt.where(Restaurant.city.ilike(target_city.strip()))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if query:
        like = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                Restaurant.name.ilike(like),
                Restaurant.cuisine.ilike(like),
                Restaurant.description.ilike(like),
            )
        )
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= max_price_band)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    restaurants = db.scalars(stmt.limit(200)).unique().all()

    results: list[dict] = []
    skipped_reasons: list[str] = []
    for r in restaurants:
        available, reason = restaurant_availability(r)
        if open_only and not available:
            skipped_reasons.append(f"{r.id} ({reason})")
            continue

        matching = [
            d for d in r.dishes
            if _dish_allowed(d, effective_diet, allergens).allowed
        ]
        if not matching:
            continue

        eta = _restaurant_eta(r, dest)
        if max_eta_minutes is not None and eta["eta_minutes"] > max_eta_minutes:
            continue

        cheapest = min(d.price for d in matching)
        results.append({
            **safety.sanitize_restaurant_payload(r),
            "eta_minutes": eta["eta_minutes"],
            "distance_km": eta["distance_km"],
            "compatible_dish_count": len(matching),
            "cheapest_compatible_price": cheapest,
            "top_dishes": [
                safety.sanitize_dish_payload(d)
                for d in sorted(matching, key=lambda x: (-x.rating, x.price))[:3]
            ],
        })

    results.sort(key=lambda x: (x["eta_minutes"], -x["rating"]))
    return {
        "count": len(results),
        "city": target_city,
        "restaurants": results[:limit],
        "filters": {
            "city": target_city,
            "cuisine": cuisine,
            "diet": effective_diet,
            "jain_only": jain_only,
            "excluded_allergens": sorted(safety.normalize_allergens(allergens)),
            "max_eta_minutes": max_eta_minutes,
            "open_only": open_only,
        },
        "skipped_unavailable": skipped_reasons[:20],
    }


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    *,
    include_incompatible: bool = True,
) -> dict:
    """Full menu with a per-dish safety verdict."""
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        return {"error": "restaurant_not_found", "restaurant_id": restaurant_id}

    available, reason = restaurant_availability(restaurant)
    dest = user_destination(db, user)

    dishes_out: list[dict] = []
    for d in sorted(restaurant.dishes, key=lambda x: x.price):
        verdict = safety.check_dish(d, user.diet, user.allergens)
        if not verdict.allowed and not include_incompatible:
            continue
        eta = eta_breakdown(restaurant.lat, restaurant.lng, d.prep_minutes, dest["lat"], dest["lng"])
        dishes_out.append({
            **safety.sanitize_dish_payload(d),
            "compatible": verdict.allowed,
            "violation_codes": verdict.codes,
            "violation_reasons": verdict.reasons,
            "eta_minutes": eta["eta_minutes"],
        })

    compatible = [d for d in dishes_out if d["compatible"]]
    return {
        "restaurant": {
            **safety.sanitize_restaurant_payload(restaurant),
            "is_available": available,
            "availability_reason": reason,
            "eta_minutes": _restaurant_eta(restaurant, dest)["eta_minutes"],
        },
        "dishes": dishes_out,
        "dish_count": len(dishes_out),
        "compatible_count": len(compatible),
        "user_diet": user.diet,
        "user_allergens": sorted(safety.normalize_allergens(user.allergens)),
    }


def search_dishes(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    restaurant_id: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    diet: str | None = None,
    jain_only: bool = False,
    exclude_allergens: list[str] | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    spice_level: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_eta_minutes: int | None = None,
    open_only: bool = True,
    limit: int = 25,
) -> dict:
    """Dish-level search across the whole catalog, safety-filtered."""
    allergens = exclude_allergens if exclude_allergens is not None else list(user.allergens or [])
    effective_diet = diet or user.diet
    dest = user_destination(db, user)
    target_city = city or user.city

    filters = DishFilters(
        diet=None,  # diet is applied via safety.check_dish for full reasons
        jain_only=jain_only,
        min_price=min_price,
        max_price=max_price,
        min_rating=min_rating,
        spice_level=spice_level,
        min_spice=min_spice,
        max_spice=max_spice,
        query=query,
    )
    stmt = select(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id)
    stmt = _apply_dish_filters(stmt, filters)
    if restaurant_id:
        stmt = stmt.where(Dish.restaurant_id == restaurant_id)
    if target_city:
        stmt = stmt.where(Restaurant.city.ilike(target_city.strip()))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    dishes = db.scalars(stmt.limit(600)).unique().all()

    out: list[dict] = []
    rejected: list[dict] = []
    for d in dishes:
        r = d.restaurant
        available, reason = restaurant_availability(r)
        if open_only and not available:
            continue
        verdict = safety.check_dish(d, effective_diet, allergens)
        if not verdict.allowed:
            if len(rejected) < 10:
                rejected.append({
                    "dish_id": d.id,
                    "name": d.name,
                    "restaurant": r.name,
                    "codes": verdict.codes,
                    "reason": verdict.reasons[0] if verdict.reasons else "",
                })
            continue
        eta = eta_breakdown(r.lat, r.lng, d.prep_minutes, dest["lat"], dest["lng"])
        if max_eta_minutes is not None and eta["eta_minutes"] > max_eta_minutes:
            continue
        out.append({
            **safety.sanitize_dish_payload(d),
            "restaurant_name": safety.sanitize_untrusted(r.name, 160),
            "restaurant_city": r.city,
            "restaurant_cuisine": r.cuisine,
            "restaurant_rating": r.rating,
            "is_open": available,
            "eta_minutes": eta["eta_minutes"],
            "distance_km": eta["distance_km"],
        })

    out.sort(key=lambda x: (x["eta_minutes"], -x["rating"], x["price"]))
    return {
        "count": len(out),
        "dishes": out[:limit],
        "rejected_examples": rejected,
        "filters": {
            "query": query,
            "city": target_city,
            "diet": effective_diet,
            "excluded_allergens": sorted(safety.normalize_allergens(allergens)),
            "min_price": min_price,
            "max_price": max_price,
            "spice_level": spice_level,
            "max_eta_minutes": max_eta_minutes,
        },
    }


def list_cuisines(db: Session, city: str | None = None) -> list[str]:
    stmt = select(Restaurant.cuisine).distinct()
    if city:
        stmt = stmt.where(Restaurant.city.ilike(city))
    return sorted({c for (c,) in db.execute(stmt).all() if c})


def list_cities(db: Session) -> list[str]:
    return sorted({c for (c,) in db.execute(select(Restaurant.city).distinct()).all() if c})
