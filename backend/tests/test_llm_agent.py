"""LLM-mode behaviour, exercised with a scripted client (no network)."""
from __future__ import annotations

import pytest

from app.agent import runtime
from app.agent.llm import LLMClient, LLMReply, LLMToolCall


class ScriptedClient(LLMClient):
    """Replays a fixed list of replies — lets us test the tool loop offline."""

    provider = "scripted"

    def __init__(self, script: list[LLMReply]):
        self.script = list(script)
        self.seen_messages: list[list[dict]] = []

    def chat(self, messages, tools):
        self.seen_messages.append(messages)
        return self.script.pop(0)


@pytest.fixture()
def llm_mode(monkeypatch):
    def _enable(script: list[LLMReply]):
        client = ScriptedClient(script)
        monkeypatch.setattr(runtime, "build_client", lambda: client)
        return client
    return _enable


def _place_one(client, headers, dish) -> dict:
    client.post("/api/cart/items", headers=headers, json={"dish_id": dish.id, "quantity": 1})
    preview = client.post("/api/orders/preview", headers=headers).json()
    placed = client.post(
        "/api/orders", headers=headers,
        json={"confirmation_id": preview["confirmation_id"],
              "allow_over_budget": True, "approve_over_threshold": True},
    )
    assert placed.status_code == 201, placed.text
    return placed.json()


def test_llm_mode_tracks_when_the_model_calls_the_tool(client, make_user, veg_dish, llm_mode):
    headers, _ = make_user(diet="veg", city="Bengaluru", budget=5000)
    order = _place_one(client, headers, veg_dish)

    llm_mode([
        LLMReply(tool_calls=[LLMToolCall(id="c1", name="track_order", arguments={})]),
        LLMReply(content="Your order is on its way."),
    ])

    turn = client.post("/api/chat", headers=headers, json={"message": "where is my order"}).json()
    assert turn["mode"] == "llm"
    assert turn["reply"] == "Your order is on its way."
    assert "track_order" in [t["tool"] for t in turn["tool_calls"]]


def test_llm_mode_falls_back_when_the_model_ignores_tracking(client, make_user, veg_dish, llm_mode):
    """A text-only reply to "where is my order" must not leave the user stuck."""
    headers, _ = make_user(diet="veg", city="Bengaluru", budget=5000)
    order = _place_one(client, headers, veg_dish)

    llm_mode([LLMReply(content="I'm not sure, sorry.")])

    turn = client.post("/api/chat", headers=headers, json={"message": "where is my order"}).json()
    assert order["order_id"] in turn["reply"]
    assert "track_order" in [t["tool"] for t in turn["tool_calls"]]
    assert turn["mode"] == "llm+planner"


def test_llm_mode_falls_back_when_the_model_ignores_cancel(client, make_user, veg_dish, llm_mode):
    headers, _ = make_user(diet="veg", city="Bengaluru", budget=5000)
    order = _place_one(client, headers, veg_dish)

    llm_mode([LLMReply(content="Sorry, I can't do that.")])

    turn = client.post("/api/chat", headers=headers, json={"message": "cancel my order"}).json()
    assert "cancel" in turn["reply"].lower()
    tracked = client.get(f"/api/orders/{order['order_id']}", headers=headers).json()
    assert tracked["status"] == "CANCELLED"


def test_llm_mode_does_not_override_a_real_cancel_call(client, make_user, veg_dish, llm_mode):
    headers, _ = make_user(diet="veg", city="Bengaluru", budget=5000)
    _place_one(client, headers, veg_dish)

    llm_mode([
        LLMReply(tool_calls=[LLMToolCall(id="c1", name="cancel_order", arguments={})]),
        LLMReply(content="Cancelled for you."),
    ])
    turn = client.post("/api/chat", headers=headers, json={"message": "cancel my order"}).json()
    assert turn["mode"] == "llm"
    assert turn["reply"] == "Cancelled for you."


def test_account_context_lists_orders_for_the_model(client, make_user, veg_dish, llm_mode):
    headers, _ = make_user(diet="veg", city="Bengaluru", budget=5000)
    order = _place_one(client, headers, veg_dish)

    client_script = llm_mode([LLMReply(content="ok")])
    client.post("/api/chat", headers=headers, json={"message": "hello"})

    system_prompt = client_script.seen_messages[0][0]["content"]
    assert "ACCOUNT CONTEXT" in system_prompt
    assert order["order_id"] in system_prompt


def test_wrong_order_id_error_lists_the_valid_ids(db):
    from sqlalchemy import select

    from app.db.models import Dish, User
    from app.services import tools

    import uuid
    user = User(email=f"llm-{uuid.uuid4().hex[:8]}@test.dev", hashed_password="x",
                diet="veg", allergens=[], default_budget=100000, city="Bengaluru")
    db.add(user); db.commit(); db.refresh(user)
    dish = db.scalars(select(Dish).where(Dish.veg_type == "veg", Dish.allergens == [])).first()
    tools.add_to_cart(db, user, dish_id=dish.id)
    preview = tools.preview_order(db, user)
    placed = tools.place_order(db, user, confirmation_id=preview["confirmation_id"])

    result = tools.track_order(db, user, order_id="ORD-00000000")
    assert result["ok"] is False
    assert result["error"]["code"] == "order_not_found"
    assert placed["order_id"] in result["error"]["message"]
    assert placed["order_id"] in result["error"]["recent_order_ids"]
