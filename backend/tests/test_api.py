"""Cross-cutting API tests: health, metadata, error handling, SSE."""
from __future__ import annotations

import pytest


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["catalog"]["restaurants"] == 120
    assert body["catalog"]["dishes"] == 3000


def test_eval_health_reports_seeded_catalog(client, make_user):
    headers, _ = make_user()
    response = client.get("/api/eval/health", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["restaurants"] == 120
    assert body["intents"] == 40


def test_eval_metadata_documents_the_contract(client):
    body = client.get("/api/eval/metadata").json()
    assert len(body["tool_names"]) == 8
    assert body["mcp_endpoint"] == "/mcp"
    assert body["high_value_approval_threshold"] == 2000
    assert body["order_lifecycle"][0] == "PLACED"


def test_eval_intents_requires_auth(client):
    assert client.get("/api/eval/intents").status_code == 401


def test_eval_intents_returns_official_data(client, make_user):
    headers, _ = make_user()
    body = client.get("/api/eval/intents", headers=headers).json()
    assert body["count"] == 40
    assert body["intents"][0]["id"] == 1


def test_facets_endpoint(client, make_user):
    headers, _ = make_user()
    body = client.get("/api/catalog/facets", headers=headers).json()
    assert "Bengaluru" in body["cities"]
    assert "Biryani" in body["cuisines"]
    assert "peanut" in body["allergens"]


def test_restaurant_detail(client, make_user):
    headers, _ = make_user()
    response = client.get("/api/restaurants/R001", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "R001"
    assert body["dish_count"] == 25
    assert "eta_minutes" in body


def test_restaurant_detail_404(client, make_user):
    headers, _ = make_user()
    assert client.get("/api/restaurants/R999", headers=headers).status_code == 404


def test_menu_endpoint(client, make_user):
    headers, _ = make_user()
    body = client.get("/api/restaurants/R001/menu", headers=headers).json()
    assert body["dish_count"] == 25


def test_dishes_endpoint_filters(client, make_user):
    headers, _ = make_user(diet="veg")
    body = client.get("/api/dishes?city=Chennai&max_price=200&limit=10", headers=headers).json()
    for dish in body["dishes"]:
        assert dish["price"] <= 200
        assert dish["veg_type"] == "veg"


def test_openapi_schema_is_valid(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"]
    paths = schema["paths"]
    for required in [
        "/api/eval/token", "/api/auth/register", "/api/auth/login",
        "/api/restaurants", "/api/cart", "/api/orders", "/api/orders/preview", "/api/chat",
    ]:
        assert required in paths, required


def test_protected_endpoints_require_auth(client):
    for path in ["/api/cart", "/api/orders", "/api/restaurants", "/api/sessions", "/api/auth/me"]:
        assert client.get(path).status_code == 401, path


def test_unknown_endpoint_returns_404(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_order_events_sse_stream(client, make_user, veg_dish):
    headers, _ = make_user(budget=100000)
    client.post("/api/cart/items", headers=headers, json={"dish_id": veg_dish.id})
    cid = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    order = client.post("/api/orders", headers=headers,
                        json={"confirmation_id": cid, "allow_over_budget": True,
                              "approve_over_threshold": True}).json()

    with client.stream("GET", f"/api/orders/{order['order_id']}/events?poll_seconds=0.5",
                       headers=headers) as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        first_chunk = next(response.iter_text())
    assert "event: status" in first_chunk or first_chunk == ""
