"""MCP server tests: tool contracts, authentication and user isolation."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.deps import user_from_token
from app.core.security import create_access_token
from app.db.models import Dish, User
from app.mcp_server.server import BearerAuthMiddleware, create_app
from app.services import tools


def _user(db, diet="veg", allergens=None, city="Bengaluru", budget=5000) -> User:
    import uuid

    user = User(
        email=f"mcp-{uuid.uuid4().hex[:8]}@test.dev", hashed_password="x",
        diet=diet, allergens=allergens or [], default_budget=budget, city=city,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# --------------------------------------------------------------------------- #
# The eight tools
# --------------------------------------------------------------------------- #
def test_exactly_eight_public_tools():
    assert len(tools.TOOL_NAMES) == 8
    assert sorted(tools.TOOL_FUNCS) == sorted(tools.TOOL_NAMES)
    assert sorted(tools.TOOL_SCHEMAS) == sorted(tools.TOOL_NAMES)


@pytest.mark.parametrize("name", [
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
])
def test_tool_has_a_typed_schema(name):
    schema = tools.TOOL_SCHEMAS[name]
    assert schema["description"]
    assert schema["input_schema"]["type"] == "object"
    assert "properties" in schema["input_schema"]


def test_search_restaurants_tool(db):
    user = _user(db)
    result = tools.search_restaurants(db, user, city="Bengaluru", limit=3)
    assert result["count"] > 0
    assert result["restaurants"][0]["eta_minutes"] > 0
    assert result["filters"]["diet"] == "veg"


def test_search_restaurants_no_match_gives_hint(db):
    user = _user(db)
    result = tools.search_restaurants(db, user, city="Bengaluru", cuisine="Martian", limit=3)
    assert result["count"] == 0
    assert "hint" in result


def test_get_menu_tool(db):
    user = _user(db)
    result = tools.get_menu(db, user, restaurant_id="R001")
    assert result["dish_count"] == 25
    assert result["restaurant"]["id"] == "R001"


def test_get_menu_unknown_restaurant(db):
    user = _user(db)
    assert tools.get_menu(db, user, restaurant_id="R999")["error"] == "restaurant_not_found"


def test_add_to_cart_tool_and_view_cart(db):
    user = _user(db)
    dish = db.scalars(select(Dish).where(Dish.veg_type == "veg", Dish.allergens == [])).first()
    added = tools.add_to_cart(db, user, dish_id=dish.id, quantity=2)
    assert added["ok"] is True
    assert added["cart"]["line_count"] == 1

    cart = tools.view_cart(db, user)
    assert cart["items"][0]["dish_id"] == dish.id


def test_add_to_cart_rejects_bad_input_gracefully(db):
    user = _user(db)
    assert tools.add_to_cart(db, user, dish_id="D9999")["error"]["code"] == "dish_not_found"
    assert tools.add_to_cart(db, user, dish_id="D0001", quantity=0)["error"]["code"] == "invalid_quantity"


def test_preview_and_place_flow(db):
    user = _user(db, budget=100000)
    dish = db.scalars(select(Dish).where(Dish.veg_type == "veg", Dish.allergens == [])).first()
    tools.add_to_cart(db, user, dish_id=dish.id)

    preview = tools.preview_order(db, user)
    assert preview["ok"] and preview["confirmation_id"]
    assert preview["status"] in ("ok", "needs_approval")

    placed = tools.place_order(db, user, confirmation_id=preview["confirmation_id"])
    assert placed["ok"] is True
    assert placed["order_id"].startswith("ORD-")


def test_track_and_cancel_order(db):
    user = _user(db, budget=100000)
    dish = db.scalars(select(Dish).where(Dish.veg_type == "veg", Dish.allergens == [])).first()
    tools.add_to_cart(db, user, dish_id=dish.id)
    preview = tools.preview_order(db, user)
    order = tools.place_order(db, user, confirmation_id=preview["confirmation_id"])

    tracked = tools.track_order(db, user, order_id=order["order_id"])
    assert tracked["status"] == "PLACED"

    cancelled = tools.cancel_order(db, user, order_id=order["order_id"], reason="test")
    assert cancelled["status"] == "CANCELLED"


def test_tool_user_isolation(db):
    alice = _user(db, budget=100000)
    bob = _user(db, budget=100000)
    dish = db.scalars(select(Dish).where(Dish.veg_type == "veg", Dish.allergens == [])).first()

    tools.add_to_cart(db, alice, dish_id=dish.id)
    preview = tools.preview_order(db, alice)
    order = tools.place_order(db, alice, confirmation_id=preview["confirmation_id"])

    assert tools.view_cart(db, bob)["line_count"] == 0
    assert tools.track_order(db, bob, order_id=order["order_id"])["error"]["code"] == "order_not_found"
    assert tools.place_order(db, bob, confirmation_id=preview["confirmation_id"])["error"]["code"] == "forbidden"


# --------------------------------------------------------------------------- #
# Transport authentication
# --------------------------------------------------------------------------- #
def test_mcp_endpoint_rejects_missing_token():
    with TestClient(create_app()) as client:
        response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert response.status_code == 401
        assert "Unauthorized" in response.text


def test_mcp_endpoint_rejects_invalid_token():
    with TestClient(create_app()) as client:
        response = client.post(
            "/mcp",
            headers={"Authorization": "Bearer not-a-real-token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
        )
        assert response.status_code == 401


def test_mcp_accepts_valid_token(client, make_user):
    headers, _ = make_user()
    with TestClient(create_app()) as mcp_client:
        response = mcp_client.post(
            "/mcp",
            headers={**headers, "Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0"},
                },
            },
        )
        assert response.status_code == 200


def test_token_resolution_rejects_garbage(db):
    assert user_from_token(db, "garbage") is None
    assert user_from_token(db, "") is None


def test_token_resolution_rejects_unknown_user(db):
    token = create_access_token(999999)
    assert user_from_token(db, token) is None


def test_bearer_middleware_is_wrapping_the_transport():
    app = create_app()
    assert isinstance(app, BearerAuthMiddleware)
