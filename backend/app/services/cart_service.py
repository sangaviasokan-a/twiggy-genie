"""Cart operations and pricing.

The cart is always re-validated against the catalog on read: a dish that has
become unavailable, a restaurant that has closed, or a preference the user has
since changed is surfaced rather than silently kept.
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import CartItem, Dish, Restaurant, SafetyEvent, User
from app.services import safety
from app.services.catalog import restaurant_availability, user_destination
from app.services.eta import eta_breakdown

MAX_ITEM_QUANTITY = 50


def error(code: str, message: str, **extra) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


def compute_totals(lines: list[dict]) -> dict:
    """lines: [{"unit_price": float, "quantity": int}]"""
    subtotal = round(sum(float(l["unit_price"]) * int(l["quantity"]) for l in lines), 2)
    taxes = round(subtotal * settings.taxes_rate, 2)
    delivery_fee = 0.0 if subtotal >= settings.free_delivery_threshold else float(settings.delivery_fee)
    if subtotal <= 0:
        delivery_fee = 0.0
    total = round(subtotal + taxes + delivery_fee, 2)
    return {
        "subtotal": subtotal,
        "taxes": taxes,
        "delivery_fee": delivery_fee,
        "total": total,
        "tax_rate": settings.taxes_rate,
        "free_delivery_threshold": settings.free_delivery_threshold,
    }


def cart_fingerprint(lines: list[dict], restaurant_ids: list[str]) -> str:
    """Stable hash of the cart contents. Used to detect a cart that changed
    between preview and placement."""
    canonical = json.dumps(
        {
            "items": sorted(
                ({"dish_id": l["dish_id"], "quantity": int(l["quantity"]),
                  "unit_price": round(float(l["unit_price"]), 2)} for l in lines),
                key=lambda x: x["dish_id"],
            ),
            "restaurants": sorted(set(restaurant_ids)),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_items(db: Session, user: User) -> list[CartItem]:
    return list(
        db.scalars(
            select(CartItem).where(CartItem.user_id == user.id).order_by(CartItem.id)
        ).all()
    )


def _log(db: Session, user_id: int, kind: str, detail: str, payload: dict | None = None) -> None:
    db.add(SafetyEvent(user_id=user_id, kind=kind, detail=detail, payload=payload or {}))


def validate_item(db: Session, user: User, dish: Dish) -> dict:
    """Full pre-add validation. Returns {"ok": bool, ...}."""
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        return error("restaurant_not_found", f"Dish {dish.id} has no valid restaurant.")

    available, reason = restaurant_availability(restaurant)
    if not available:
        msg = (
            f"{restaurant.name} is currently closed, so {dish.name} cannot be ordered right now."
            if reason == "restaurant_closed"
            else f"{restaurant.name} is outside its opening hours ({restaurant.open_hours})."
        )
        _log(db, user.id, "availability", msg, {"dish_id": dish.id, "reason": reason})
        return error("restaurant_unavailable", msg, availability_reason=reason,
                     restaurant_id=restaurant.id, restaurant_name=restaurant.name)

    verdict = safety.check_dish(dish, user.diet, user.allergens)
    if not verdict.allowed:
        kind = "allergen" if any("ALLERGEN" in c for c in verdict.codes) else "diet"
        _log(db, user.id, kind, verdict.reasons[0] if verdict.reasons else "rejected",
             {"dish_id": dish.id, "codes": verdict.codes})
        return error(
            "dietary_violation" if kind == "diet" else "allergen_violation",
            verdict.reasons[0] if verdict.reasons else f"{dish.name} is not safe for your profile.",
            codes=verdict.codes,
            reasons=verdict.reasons,
            dish_id=dish.id,
        )
    return {"ok": True}


def add_item(db: Session, user: User, dish_id: str, quantity: int = 1) -> dict:
    if quantity < 1:
        return error("invalid_quantity", "Quantity must be at least 1.")
    if quantity > MAX_ITEM_QUANTITY:
        return error("invalid_quantity", f"Maximum quantity per item is {MAX_ITEM_QUANTITY}.")

    dish = db.get(Dish, dish_id)
    if dish is None:
        return error("dish_not_found", f"No dish with id '{dish_id}'.")

    check = validate_item(db, user, dish)
    if not check["ok"]:
        db.commit()  # persist the safety event
        return check

    existing = db.scalar(
        select(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish_id)
    )
    if existing:
        new_qty = existing.quantity + quantity
        if new_qty > MAX_ITEM_QUANTITY:
            return error("invalid_quantity", f"Maximum quantity per item is {MAX_ITEM_QUANTITY}.")
        existing.quantity = new_qty
        existing.unit_price = dish.price
    else:
        db.add(CartItem(
            user_id=user.id, dish_id=dish_id, quantity=quantity, unit_price=dish.price
        ))
    db.commit()

    cart = view_cart(db, user)
    return {
        "ok": True,
        "added": {
            "dish_id": dish.id,
            "name": dish.name,
            "quantity": quantity,
            "unit_price": dish.price,
            "restaurant_id": dish.restaurant_id,
            "restaurant_name": dish.restaurant.name,
        },
        "message": f"Added {quantity} × {dish.name} from {dish.restaurant.name}.",
        "cart": cart,
    }


def set_quantity(db: Session, user: User, dish_id: str, quantity: int) -> dict:
    if quantity < 0 or quantity > MAX_ITEM_QUANTITY:
        return error("invalid_quantity", f"Quantity must be between 0 and {MAX_ITEM_QUANTITY}.")
    item = db.scalar(
        select(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish_id)
    )
    if item is None:
        return error("not_in_cart", f"Dish '{dish_id}' is not in your cart.")
    if quantity == 0:
        db.delete(item)
        db.commit()
        return {"ok": True, "message": "Item removed from cart.", "cart": view_cart(db, user)}

    dish = item.dish
    check = validate_item(db, user, dish)
    if not check["ok"]:
        db.commit()  # persist the safety event
        return check
    item.quantity = quantity
    item.unit_price = dish.price
    db.commit()
    return {
        "ok": True,
        "message": f"Updated {dish.name} to {quantity}.",
        "cart": view_cart(db, user),
    }


def remove_item(db: Session, user: User, dish_id: str) -> dict:
    result = db.execute(
        delete(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish_id)
    )
    db.commit()
    if result.rowcount == 0:
        return error("not_in_cart", f"Dish '{dish_id}' is not in your cart.")
    return {"ok": True, "message": "Item removed from cart.", "cart": view_cart(db, user)}


def clear_cart(db: Session, user: User) -> dict:
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()
    return {"ok": True, "message": "Cart cleared.", "cart": view_cart(db, user)}


def build_lines(db: Session, user: User, items: list[CartItem] | None = None) -> list[dict]:
    """Serialise cart rows, re-checking safety and availability."""
    items = items if items is not None else get_items(db, user)
    dest = user_destination(db, user)
    lines: list[dict] = []
    for item in items:
        dish = item.dish
        restaurant = db.get(Restaurant, dish.restaurant_id)
        available, reason = restaurant_availability(restaurant)
        verdict = safety.check_dish(dish, user.diet, user.allergens)
        eta = eta_breakdown(restaurant.lat, restaurant.lng, dish.prep_minutes, dest["lat"], dest["lng"])
        issues: list[str] = []
        if not available:
            issues.append("restaurant_unavailable")
        if not verdict.allowed:
            issues.extend(verdict.codes)
        if abs(item.unit_price - dish.price) > 0.001:
            issues.append("price_changed")
        lines.append({
            "dish_id": dish.id,
            "name": dish.name,
            "restaurant_id": restaurant.id,
            "restaurant_name": restaurant.name,
            "quantity": item.quantity,
            "unit_price": dish.price,
            "captured_unit_price": item.unit_price,
            "line_total": round(dish.price * item.quantity, 2),
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "spice_level": dish.spice_level,
            "allergens": list(dish.allergens or []),
            "prep_minutes": dish.prep_minutes,
            "eta_minutes": eta["eta_minutes"],
            "is_available": available,
            "availability_reason": reason,
            "safety_ok": verdict.allowed,
            "safety_codes": verdict.codes,
            "issues": issues,
            "cross_city": restaurant.city.strip().lower() != (user.city or "").strip().lower(),
            "restaurant_city": restaurant.city,
        })
    return lines


def cart_eta_minutes(db: Session, user: User, lines: list[dict]) -> int:
    """Cart ETA = the slowest restaurant in the basket."""
    if not lines:
        return 0
    dest = user_destination(db, user)
    by_restaurant: dict[str, int] = {}
    for line in lines:
        restaurant = db.get(Restaurant, line["restaurant_id"])
        if restaurant is None:
            continue
        current = by_restaurant.get(restaurant.id, 0)
        by_restaurant[restaurant.id] = max(current, int(line["prep_minutes"]))
    best = 0
    for rid, prep in by_restaurant.items():
        restaurant = db.get(Restaurant, rid)
        eta = eta_breakdown(restaurant.lat, restaurant.lng, prep, dest["lat"], dest["lng"])
        best = max(best, eta["eta_minutes"])
    return best


def view_cart(db: Session, user: User) -> dict:
    lines = build_lines(db, user)
    totals = compute_totals(lines)
    restaurant_ids = sorted({l["restaurant_id"] for l in lines})
    names = sorted({l["restaurant_name"] for l in lines})
    warnings: list[str] = []
    for line in lines:
        if line["cross_city"]:
            warnings.append(
                f"{line['restaurant_name']} is in {line['restaurant_city']}, outside your "
                f"delivery city ({user.city}). Delivery time reflects the real distance."
            )
        if "price_changed" in line["issues"]:
            warnings.append(f"The price of {line['name']} changed since it was added.")
    return {
        "ok": True,
        "items": lines,
        "warnings": sorted(set(warnings)),
        "item_count": sum(l["quantity"] for l in lines),
        "line_count": len(lines),
        "restaurant_ids": restaurant_ids,
        "restaurant_names": names,
        **totals,
        "eta_minutes": cart_eta_minutes(db, user, lines),
        "budget": user.default_budget,
        "over_budget": totals["total"] > float(user.default_budget or 0) if user.default_budget else False,
        "requires_high_value_approval": totals["total"] > settings.high_value_approval_threshold,
        "has_blocking_issues": any(l["issues"] for l in lines),
        "fingerprint": cart_fingerprint(lines, restaurant_ids),
        "destination": user_destination(db, user),
    }
