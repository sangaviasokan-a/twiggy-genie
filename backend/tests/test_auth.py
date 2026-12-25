"""Authentication, user isolation and profile tests."""
from __future__ import annotations

import uuid

import pytest


def test_register_returns_token_and_user(client):
    email = f"a-{uuid.uuid4().hex[:8]}@example.com"
    response = client.post("/api/auth/register", json={
        "email": email, "password": "a-strong-password", "full_name": "Asha",
        "diet": "jain", "allergens": ["peanuts"], "default_budget": 900, "city": "Pune",
    })
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["diet"] == "jain"
    # "peanuts" must be normalised to the canonical allergen vocabulary
    assert body["user"]["allergens"] == ["peanut"]


def test_register_rejects_duplicate_email(client, registered_user):
    response = client.post("/api/auth/register", json={
        "email": registered_user["email"], "password": "another-password",
    })
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "email_taken"


def test_register_rejects_short_password(client):
    response = client.post("/api/auth/register", json={
        "email": f"b-{uuid.uuid4().hex[:8]}@example.com", "password": "short",
    })
    assert response.status_code == 422


def test_register_rejects_unknown_allergen(client):
    response = client.post("/api/auth/register", json={
        "email": f"c-{uuid.uuid4().hex[:8]}@example.com", "password": "a-strong-password",
        "allergens": ["unicorn_dust"],
    })
    assert response.status_code == 422


def test_login_success_and_failure(client, registered_user):
    ok = client.post("/api/auth/login", json={
        "email": registered_user["email"], "password": registered_user["password"],
    })
    assert ok.status_code == 200
    assert ok.json()["access_token"]

    bad = client.post("/api/auth/login", json={
        "email": registered_user["email"], "password": "wrong-password",
    })
    assert bad.status_code == 401
    assert bad.json()["detail"]["code"] == "invalid_credentials"


def test_me_requires_token(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_me_returns_profile(client, registered_user):
    response = client.get("/api/auth/me", headers=registered_user["headers"])
    assert response.status_code == 200
    assert response.json()["email"] == registered_user["email"]


def test_update_profile_changes_preferences(client, registered_user):
    response = client.patch("/api/users/me", headers=registered_user["headers"], json={
        "diet": "eggetarian", "allergens": ["dairy"], "default_budget": 1200, "city": "Mumbai",
    })
    assert response.status_code == 200
    body = response.json()
    assert body["diet"] == "eggetarian"
    assert body["allergens"] == ["dairy"]
    assert body["default_budget"] == 1200
    assert body["city"] == "Mumbai"


def test_eval_token_creates_isolated_users(client):
    first = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": ["peanuts"], "city": "Chennai", "budget": 500,
    })
    second = client.post("/api/eval/token", json={
        "diet": "veg", "allergens": ["peanuts"], "city": "Chennai", "budget": 500,
    })
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["token"] != second.json()["token"]
    assert first.json()["user_id"] != second.json()["user_id"]
    assert first.json()["profile"]["allergens"] == ["peanut"]


def test_eval_token_validates_input(client):
    assert client.post("/api/eval/token", json={"diet": "carnivore"}).status_code == 422
    assert client.post("/api/eval/token", json={"city": "Atlantis"}).status_code == 422
    assert client.post("/api/eval/token", json={"budget": -10}).status_code == 422


def test_eval_token_works_as_mcp_bearer(client, make_user):
    headers, body = make_user()
    assert client.get("/api/cart", headers=headers).status_code == 200


def test_carts_are_isolated_between_users(client, make_user, veg_dish):
    alice, _ = make_user()
    bob, _ = make_user()

    added = client.post("/api/cart/items", headers=alice,
                        json={"dish_id": veg_dish.id, "quantity": 2})
    assert added.status_code == 201

    alice_cart = client.get("/api/cart", headers=alice).json()
    bob_cart = client.get("/api/cart", headers=bob).json()
    assert alice_cart["line_count"] == 1
    assert bob_cart["line_count"] == 0


def test_orders_are_isolated_between_users(client, make_user, veg_dish):
    alice, _ = make_user(budget=10000)
    bob, _ = make_user(budget=10000)

    client.post("/api/cart/items", headers=alice, json={"dish_id": veg_dish.id, "quantity": 1})
    preview = client.post("/api/orders/preview", headers=alice).json()
    placed = client.post("/api/orders", headers=alice,
                         json={"confirmation_id": preview["confirmation_id"],
                               "allow_over_budget": True, "approve_over_threshold": True})
    assert placed.status_code == 201
    order_id = placed.json()["order_id"]

    assert client.get(f"/api/orders/{order_id}", headers=alice).status_code == 200
    assert client.get(f"/api/orders/{order_id}", headers=bob).status_code == 404
    assert client.get("/api/orders", headers=bob).json()["count"] == 0


def test_address_crud(client, registered_user):
    headers = registered_user["headers"]
    created = client.post("/api/users/me/addresses", headers=headers, json={
        "label": "Office", "line1": "12 MG Road", "city": "Bengaluru",
        "lat": 12.9750, "lng": 77.6050, "is_default": True,
    })
    assert created.status_code == 201
    address_id = created.json()["id"]

    listed = client.get("/api/users/me/addresses", headers=headers).json()
    assert any(a["id"] == address_id for a in listed)

    updated = client.patch(f"/api/users/me/addresses/{address_id}", headers=headers, json={
        "label": "Home", "line1": "99 Residency Road", "city": "Bengaluru",
        "lat": 12.9700, "lng": 77.6000, "is_default": True,
    })
    assert updated.status_code == 200
    assert updated.json()["line1"] == "99 Residency Road"

    assert client.delete(f"/api/users/me/addresses/{address_id}", headers=headers).status_code == 204


def test_address_of_another_user_is_not_editable(client, make_user, registered_user):
    headers, _ = make_user()
    mine = client.post("/api/users/me/addresses", headers=registered_user["headers"], json={
        "label": "Home", "line1": "1 Test Lane", "city": "Bengaluru",
        "lat": 12.97, "lng": 77.60,
    }).json()
    response = client.delete(f"/api/users/me/addresses/{mine['id']}", headers=headers)
    assert response.status_code == 404


def test_logout_endpoint(client, registered_user):
    response = client.post("/api/auth/logout", headers=registered_user["headers"])
    assert response.status_code == 200
    assert response.json()["ok"] is True
