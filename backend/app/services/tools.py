"""The eight commerce tools — single source of truth.

Both the MCP server (external clients: Claude, ChatGPT, Gemini, MCP Inspector)
and the in-app Genie agent call *these* functions. There is exactly one
implementation of each tool, so an external client and the built-in agent can
never drift apart in behaviour or safety.

Every function takes an explicit ``(db, user)`` pair: the authenticated owner is
resolved by the transport layer and never by the model.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import User
from app.services import cart_service, catalog, confirmation, orders

TOOL_NAMES = [
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
]


def search_restaurants(
    db: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    diet: str | None = None,
    max_dish_price: float | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    open_only: bool = True,
    limit: int = 10,
) -> dict:
    result = catalog.search_restaurants(
        db, user,
        city=city, cuisine=cuisine, query=query, diet=diet,
        min_rating=min_rating, max_eta_minutes=max_eta_minutes,
        open_only=open_only, limit=max(1, min(limit, 50)),
    )
    if max_dish_price is not None:
        kept = []
        for r in result["restaurants"]:
            affordable = [
                d for d in r["top_dishes"] if d["price"] <= max_dish_price
            ]
            if r["cheapest_compatible_price"] <= max_dish_price:
                r["affordable_dishes"] = affordable
                kept.append(r)
        result["restaurants"] = kept
        result["count"] = len(kept)
        result["filters"]["max_dish_price"] = max_dish_price
    if not result["restaurants"]:
        result["hint"] = (
            "No restaurant matched. Try widening the city, dropping the cuisine filter, "
            "or increasing the price or ETA limit."
        )
    return result


def get_menu(
    db: Session,
    user: User,
    *,
    restaurant_id: str,
    include_incompatible: bool = True,
) -> dict:
    return catalog.get_menu(db, user, restaurant_id, include_incompatible=include_incompatible)


def search_dishes(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    restaurant_id: str | None = None,
    diet: str | None = None,
    jain_only: bool = False,
    min_price: float | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    spice_level: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_eta_minutes: int | None = None,
    exclude_allergens: list[str] | None = None,
    open_only: bool = True,
    limit: int = 15,
) -> dict:
    """Dish-level search. Exposed through the REST API and used by the agent as a
    discovery aid before it picks a restaurant for ``get_menu``."""
    return catalog.search_dishes(
        db, user,
        query=query, city=city, cuisine=cuisine, restaurant_id=restaurant_id,
        diet=diet, jain_only=jain_only, min_price=min_price, max_price=max_price,
        min_rating=min_rating, spice_level=spice_level, min_spice=min_spice,
        max_spice=max_spice, max_eta_minutes=max_eta_minutes,
        exclude_allergens=exclude_allergens, open_only=open_only,
        limit=max(1, min(limit, 50)),
    )


def add_to_cart(db: Session, user: User, *, dish_id: str, quantity: int = 1) -> dict:
    return cart_service.add_item(db, user, dish_id, quantity)


def view_cart(db: Session, user: User) -> dict:
    return cart_service.view_cart(db, user)


def preview_order(db: Session, user: User) -> dict:
    return confirmation.preview_order(db, user)


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    approve_over_threshold: bool = False,
    allow_over_budget: bool = False,
) -> dict:
    return orders.place_order(
        db, user, confirmation_id,
        approve_over_threshold=approve_over_threshold,
        allow_over_budget=allow_over_budget,
    )


def _resolve_order_id(db: Session, user: User, order_id: str | None) -> str | None:
    """Fall back to the user's most recent order when no id is given.

    An LLM (or an MCP client) often knows *that* an order exists but not its id.
    Without this, track_order / cancel_order were unusable from any client that
    could not guess an ORD-... string.
    """
    if order_id:
        return order_id
    listing = orders.list_orders(db, user, limit=1)
    rows = listing.get("orders", [])
    return rows[0]["order_id"] if rows else None


def _with_recent_ids(db: Session, user: User, result: dict) -> dict:
    """If an order id was wrong, hand back the ids that would work."""
    error = result.get("error") or {}
    if error.get("code") == "order_not_found":
        listing = orders.list_orders(db, user, limit=3)
        ids = [o["order_id"] for o in listing.get("orders", [])]
        if ids:
            error["message"] = (
                f"{error.get('message', 'Order not found.')} "
                f"Your recent orders: {', '.join(ids)}."
            )
            error["recent_order_ids"] = ids
    return result


def track_order(db: Session, user: User, *, order_id: str | None = None) -> dict:
    resolved = _resolve_order_id(db, user, order_id)
    if resolved is None:
        return {"ok": False, "error": {
            "code": "no_orders",
            "message": "You haven't placed any orders yet.",
        }}
    return _with_recent_ids(db, user, orders.track_order(db, user, resolved))


def cancel_order(db: Session, user: User, *, order_id: str | None = None, reason: str = "") -> dict:
    resolved = _resolve_order_id(db, user, order_id)
    if resolved is None:
        return {"ok": False, "error": {
            "code": "no_orders",
            "message": "You haven't placed any orders yet.",
        }}
    return _with_recent_ids(db, user, orders.cancel_order(db, user, resolved, reason))


# --------------------------------------------------------------------------- #
# Dispatch table + JSON schemas (used by the agent and by documentation)
# --------------------------------------------------------------------------- #
TOOL_FUNCS: dict[str, Any] = {
    "search_restaurants": search_restaurants,
    "get_menu": get_menu,
    "add_to_cart": add_to_cart,
    "view_cart": view_cart,
    "preview_order": preview_order,
    "place_order": place_order,
    "track_order": track_order,
    "cancel_order": cancel_order,
}

TOOL_SCHEMAS: dict[str, dict] = {
    "search_restaurants": {
        "description": (
            "Find restaurants that can serve this user. Applies the user's dietary and "
            "allergen profile automatically and returns only restaurants with at least one "
            "compatible dish, plus a deterministic delivery ETA."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City, e.g. Bengaluru. Defaults to the user's city."},
                "cuisine": {"type": "string", "description": "e.g. Biryani, South Indian, Chinese"},
                "query": {"type": "string", "description": "Free-text match on restaurant name or cuisine"},
                "diet": {"type": "string", "enum": ["veg", "nonveg", "jain", "eggetarian"],
                         "description": "Override the user's diet for this search only"},
                "max_dish_price": {"type": "number", "description": "Only restaurants with a compatible dish at or below this price"},
                "min_rating": {"type": "number"},
                "max_eta_minutes": {"type": "integer", "description": "Only restaurants that can arrive within this many minutes"},
                "open_only": {"type": "boolean", "default": True},
                "limit": {"type": "integer", "default": 10, "maximum": 50},
            },
            "required": [],
        },
    },
    "get_menu": {
        "description": "Return a restaurant's full menu with a per-dish safety verdict for this user.",
        "input_schema": {
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string", "description": "e.g. R001"},
                "include_incompatible": {"type": "boolean", "default": True,
                                          "description": "Include dishes the user cannot eat, flagged with reasons"},
            },
            "required": ["restaurant_id"],
        },
    },
    "add_to_cart": {
        "description": (
            "Add a dish to the cart. Rejects unavailable restaurants, dietary violations and "
            "allergen conflicts server-side."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "dish_id": {"type": "string", "description": "e.g. D0001"},
                "quantity": {"type": "integer", "minimum": 1, "maximum": 50, "default": 1},
            },
            "required": ["dish_id"],
        },
    },
    "view_cart": {
        "description": "Show the current cart with line items, taxes, delivery fee, total and ETA.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    "preview_order": {
        "description": (
            "Validate the cart and mint a single-use confirmation id. Does NOT place an order. "
            "Returns the final total, ETA and any approval the user must give."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    "place_order": {
        "description": (
            "Place the order. Requires a confirmation_id from preview_order. The server verifies "
            "ownership, expiry, single use, an unchanged cart, availability, diet and allergens."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "confirmation_id": {"type": "string"},
                "approve_over_threshold": {"type": "boolean", "default": False,
                                            "description": "Required when the total exceeds the high-value threshold"},
                "allow_over_budget": {"type": "boolean", "default": False,
                                       "description": "Required when the total exceeds the user's budget"},
            },
            "required": ["confirmation_id"],
        },
    },
    "track_order": {
        "description": "Track an order's status and timeline.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string",
                             "description": "e.g. ORD-1A2B3C4D. Omit to track your most recent order."}
            },
            "required": [],
        },
    },
    "cancel_order": {
        "description": "Cancel an order that has not yet gone out for delivery.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {"type": "string",
                             "description": "Omit to cancel your most recent order."},
                "reason": {"type": "string"},
            },
            "required": [],
        },
    },
}


def high_value_threshold() -> float:
    return settings.high_value_approval_threshold
