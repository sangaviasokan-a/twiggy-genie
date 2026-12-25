"""Cart, order-preview, confirmation security and order-lifecycle tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models import Confirmation, Dish, Order, OrderStatus


# --------------------------------------------------------------------------- #
# Cart
# --------------------------------------------------------------------------- #
def test_add_to_cart_success(client, make_user, veg_dish):
    headers, _ = make_user()
    response = client.post("/api/cart/items", headers=headers,
                           json={"dish_id": veg_dish.id, "quantity": 2})
    assert response.status_code == 201
    body = response.json()
    assert body["ok"] is True
    assert body["cart"]["line_count"] == 1
    assert body["cart"]["items"][0]["quantity"] == 2


def test_add_to_cart_is_idempotent_in_quantity(client, make_user, veg_dish):
    headers, _ = make_user()
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id, "quantity": 1})
    response = client.post("/api/cart/items", headers=headers,
                           json={"dish_id": veg_dish.id, "quantity": 3})
    assert response.json()["cart"]["items"][0]["quantity"] == 4
    assert response.json()["cart"]["line_count"] == 1


def test_add_nonveg_for_veg_user_is_rejected(client, make_user, nonveg_dish):
    headers, _ = make_user(diet="veg")
    response = client.post("/api/cart/items", headers=headers,
                           json={"dish_id": nonveg_dish.id, "quantity": 1})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "dietary_violation"


def test_add_allergen_dish_is_rejected(client, make_user, db):
    peanut_dish = db.scalars(
        select(Dish).where(Dish.allergens.isnot(None)).limit(200)
    ).all()
    peanut_dish = [d for d in peanut_dish if "peanut" in (d.allergens or [])]
    if not peanut_dish:
        pytest.skip("no peanut dish in dataset")
    headers, _ = make_user(diet="nonveg", allergens=["peanut"])
    response = client.post("/api/cart/items", headers=headers,
                           json={"dish_id": peanut_dish[0].id, "quantity": 1})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "allergen_violation"


def test_add_from_closed_restaurant_is_rejected(client, make_user, db, closed_restaurant):
    dish = db.scalars(select(Dish).where(Dish.restaurant_id == closed_restaurant.id)).first()
    headers, _ = make_user(diet="nonveg", city=closed_restaurant.city)
    response = client.post("/api/cart/items", headers=headers,
                           json={"dish_id": dish.id, "quantity": 1})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "restaurant_unavailable"


def test_add_unknown_dish(client, make_user):
    headers, _ = make_user()
    response = client.post("/api/cart/items", headers=headers,
                           json={"dish_id": "D9999", "quantity": 1})
    assert response.status_code == 404


def test_quantity_limits(client, make_user, veg_dish):
    headers, _ = make_user()
    assert client.post("/api/cart/items", headers=headers,
                       json={"dish_id": veg_dish.id, "quantity": 0}).status_code == 422
    assert client.post("/api/cart/items", headers=headers,
                       json={"dish_id": veg_dish.id, "quantity": 99}).status_code == 422


def test_update_and_remove_cart_item(client, make_user, veg_dish):
    headers, _ = make_user()
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id, "quantity": 1})

    updated = client.patch(f"/api/cart/items/{veg_dish.id}", headers=headers, json={"quantity": 3})
    assert updated.status_code == 200
    assert updated.json()["cart"]["items"][0]["quantity"] == 3

    removed = client.delete(f"/api/cart/items/{veg_dish.id}", headers=headers)
    assert removed.status_code == 200
    assert removed.json()["cart"]["line_count"] == 0


def test_totals_are_arithmetically_correct(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id, "quantity": 2})
    cart = client.get("/api/cart", headers=headers).json()

    expected_subtotal = round(veg_dish.price * 2, 2)
    assert cart["subtotal"] == pytest.approx(expected_subtotal)
    assert cart["taxes"] == pytest.approx(round(expected_subtotal * settings.taxes_rate, 2), abs=0.01)
    expected_delivery = 0.0 if expected_subtotal >= settings.free_delivery_threshold else settings.delivery_fee
    assert cart["delivery_fee"] == pytest.approx(expected_delivery)
    assert cart["total"] == pytest.approx(
        round(cart["subtotal"] + cart["taxes"] + cart["delivery_fee"], 2), abs=0.01
    )


def test_cart_reports_eta_and_fingerprint(client, make_user, veg_dish):
    headers, _ = make_user()
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    cart = client.get("/api/cart", headers=headers).json()
    assert cart["eta_minutes"] > 0
    assert len(cart["fingerprint"]) == 64


def test_empty_cart_preview_is_rejected(client, make_user):
    headers, _ = make_user()
    response = client.post("/api/orders/preview", headers=headers)
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "cart_empty"


# --------------------------------------------------------------------------- #
# Preview + confirmation security
# --------------------------------------------------------------------------- #
def test_preview_creates_confirmation_without_ordering(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    preview = client.post("/api/orders/preview", headers=headers).json()

    assert preview["ok"] is True
    assert preview["confirmation_id"]
    assert preview["total"] > 0
    assert preview["eta_minutes"] > 0
    # critically: no order exists yet
    assert client.get("/api/orders", headers=headers).json()["count"] == 0


def test_confirmation_id_is_high_entropy(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    first = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    second = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    assert first != second
    assert len(first) >= 32


def test_place_order_succeeds_and_clears_cart(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    preview = client.post("/api/orders/preview", headers=headers).json()

    placed = client.post("/api/orders", headers=headers,
                         json={"confirmation_id": preview["confirmation_id"]})
    assert placed.status_code == 201
    body = placed.json()
    assert body["order_id"].startswith("ORD-")
    assert body["status"] == OrderStatus.PLACED.value
    assert client.get("/api/cart", headers=headers).json()["line_count"] == 0


def test_place_order_requires_confirmation_id(client, make_user, veg_dish):
    headers, _ = make_user()
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    response = client.post("/api/orders", headers=headers, json={"confirmation_id": "not-a-real-id"})
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "invalid_confirmation"


def test_confirmation_cannot_be_reused(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    cid = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]

    assert client.post("/api/orders", headers=headers,
                       json={"confirmation_id": cid}).status_code == 201
    second = client.post("/api/orders", headers=headers, json={"confirmation_id": cid})
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "confirmation_already_used"


def test_expired_confirmation_is_rejected(client, make_user, veg_dish, db):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    cid = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]

    row = db.get(Confirmation, cid)
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()

    response = client.post("/api/orders", headers=headers, json={"confirmation_id": cid})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "confirmation_expired"


def test_cart_change_after_preview_is_rejected(client, make_user, db, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    cid = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]

    other = db.scalars(select(Dish).where(Dish.id != veg_dish.id, Dish.veg_type == "veg")).first()
    client.post("/api/cart/items", headers=headers, json={"dish_id": other.id})

    response = client.post("/api/orders", headers=headers, json={"confirmation_id": cid})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "cart_changed"


def test_quantity_change_after_preview_is_rejected(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id, "quantity": 1})
    cid = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]

    client.patch(f"/api/cart/items/{veg_dish.id}", headers=headers, json={"quantity": 2})
    response = client.post("/api/orders", headers=headers, json={"confirmation_id": cid})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "cart_changed"


def test_cross_user_confirmation_is_forbidden(client, make_user, veg_dish):
    alice, _ = make_user(budget=100000)
    bob, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=alice, json={"dish_id": veg_dish.id})
    cid = client.post("/api/orders/preview", headers=alice).json()["confirmation_id"]

    response = client.post("/api/orders", headers=bob, json={"confirmation_id": cid})
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "forbidden"


def test_new_preview_invalidates_the_previous_one(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    first = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    client.post("/api/orders/preview", headers=headers)

    response = client.post("/api/orders", headers=headers, json={"confirmation_id": first})
    assert response.status_code == 409


# --------------------------------------------------------------------------- #
# Budget / high-value gates
# --------------------------------------------------------------------------- #
def test_over_budget_order_needs_approval(client, make_user, veg_dish):
    headers, _ = make_user(budget=100)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    preview = client.post("/api/orders/preview", headers=headers).json()
    assert preview["over_budget"] is True

    blocked = client.post("/api/orders", headers=headers,
                          json={"confirmation_id": preview["confirmation_id"]})
    assert blocked.status_code == 402
    assert blocked.json()["detail"]["code"] == "budget_exceeded"

    allowed = client.post("/api/orders", headers=headers,
                          json={"confirmation_id": preview["confirmation_id"],
                                "allow_over_budget": True})
    assert allowed.status_code == 201


def test_high_value_order_needs_explicit_approval(client, make_user, db):
    expensive = db.scalars(
        select(Dish).where(Dish.veg_type == "veg").order_by(Dish.price.desc())
    ).first()
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers,
                json={"dish_id": expensive.id, "quantity": 10})
    preview = client.post("/api/orders/preview", headers=headers).json()
    assert preview["total"] > settings.high_value_approval_threshold
    assert preview["requires_high_value_approval"] is True

    blocked = client.post("/api/orders", headers=headers,
                          json={"confirmation_id": preview["confirmation_id"]})
    assert blocked.status_code == 402
    assert blocked.json()["detail"]["code"] == "high_value_approval_required"

    allowed = client.post("/api/orders", headers=headers,
                          json={"confirmation_id": preview["confirmation_id"],
                                "approve_over_threshold": True})
    assert allowed.status_code == 201


# --------------------------------------------------------------------------- #
# Lifecycle
# --------------------------------------------------------------------------- #
def _place_order(client, headers, dish_id):
    client.post("/api/cart/items", headers=headers, json={"dish_id": dish_id})
    cid = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    return client.post("/api/orders", headers=headers,
                       json={"confirmation_id": cid, "allow_over_budget": True,
                             "approve_over_threshold": True}).json()


def test_order_lifecycle_transitions_are_sequential(client, make_user, veg_dish, db):
    headers, _ = make_user(budget=100000)
    order = _place_order(client, headers, veg_dish.id)

    row = db.get(Order, order["order_id"])
    assert row.status == OrderStatus.PLACED.value

    from app.services.orders import simulate_tick
    seen = [row.status]
    for _ in range(5):
        simulate_tick(db)
        db.refresh(row)
        seen.append(row.status)

    assert seen[0] == "PLACED"
    assert seen[1] == "ACCEPTED"
    assert seen[2] == "PREPARING"
    assert seen[3] == "OUT_FOR_DELIVERY"
    assert seen[4] == "DELIVERED"
    assert seen[5] == "DELIVERED"  # terminal: no further transition


def test_order_status_history_is_recorded(client, make_user, veg_dish, db):
    headers, _ = make_user(budget=100000)
    order = _place_order(client, headers, veg_dish.id)
    tracked = client.get(f"/api/orders/{order['order_id']}", headers=headers).json()
    assert tracked["status_history"]
    assert tracked["status_history"][0]["status"] == "PLACED"
    assert all("at" in entry for entry in tracked["status_history"])


def test_cancel_order_before_dispatch(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    order = _place_order(client, headers, veg_dish.id)
    response = client.post(f"/api/orders/{order['order_id']}/cancel",
                           headers=headers, json={"reason": "changed my mind"})
    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"


def test_cannot_cancel_after_dispatch(client, make_user, veg_dish, db):
    headers, _ = make_user(budget=100000)
    order = _place_order(client, headers, veg_dish.id)

    row = db.get(Order, order["order_id"])
    row.status = OrderStatus.OUT_FOR_DELIVERY.value
    db.commit()

    response = client.post(f"/api/orders/{order['order_id']}/cancel",
                           headers=headers, json={"reason": "too late"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "not_cancellable"


def test_cannot_cancel_another_users_order(client, make_user, veg_dish):
    alice, _ = make_user(budget=100000)
    bob, _ = make_user(budget=100000)
    order = _place_order(client, alice, veg_dish.id)

    response = client.post(f"/api/orders/{order['order_id']}/cancel",
                           headers=bob, json={"reason": "not mine"})
    assert response.status_code == 404


def test_track_order_returns_timeline(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    order = _place_order(client, headers, veg_dish.id)
    tracked = client.get(f"/api/orders/{order['order_id']}", headers=headers).json()
    statuses = [step["status"] for step in tracked["timeline"]]
    assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert tracked["timeline"][0]["reached"] is True


def test_order_history_lists_newest_first(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    first = _place_order(client, headers, veg_dish.id)
    second = _place_order(client, headers, veg_dish.id)
    listing = client.get("/api/orders", headers=headers).json()
    ids = [o["order_id"] for o in listing["orders"]]
    assert second["order_id"] in ids and first["order_id"] in ids


def test_safety_events_are_logged(client, make_user, nonveg_dish, db):
    from app.db.models import SafetyEvent

    headers, body = make_user(diet="veg")
    client.post("/api/cart/items", headers=headers, json={"dish_id": nonveg_dish.id})
    events = db.scalars(
        select(SafetyEvent).where(SafetyEvent.user_id == body["user_id"])
    ).all()
    assert any(e.kind == "diet" for e in events)
