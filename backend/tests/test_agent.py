"""Genie agent tests: multi-turn conversation, clarification and safety."""
from __future__ import annotations

import pytest

from app.agent.planner import parse


# --------------------------------------------------------------------------- #
# Natural-language parsing
# --------------------------------------------------------------------------- #
def test_parse_diet_and_allergens():
    parsed = parse("order something spicy under 300, no peanuts, I am vegetarian")
    assert parsed.diet == "veg"
    assert parsed.allergens == ["peanut"]
    assert parsed.price_cap == 300
    assert parsed.min_spice == 4


def test_parse_does_not_treat_a_dish_as_an_allergy():
    """'paneer' is dairy, but saying "add paneer biryani" is not declaring an
    allergy — only cued mentions count."""
    parsed = parse("add paneer biryani")
    assert parsed.allergens == []


def test_parse_cued_allergens():
    assert parse("jain food, gluten free").allergens == ["gluten"]
    assert parse("something without dairy").allergens == ["dairy"]
    assert parse("I am allergic to soy").allergens == ["soy"]


def test_parse_quantity_only_before_food_words():
    assert parse("order 10 paneer biryanis").quantity == 10
    assert parse("chicken biryani for two").quantity == 2
    # a time or a price must never be read as a quantity
    assert parse("something spicy under 300 that arrives in 30 minutes").quantity is None


def test_parse_eta():
    assert parse("arrives in 30 minutes").eta_cap == 30
    assert parse("within 45 mins").eta_cap == 45


def test_parse_cuisine():
    assert parse("chinese food please").cuisine == "Chinese"
    assert parse("a dessert under 150").cuisine == "Desserts"


def test_parse_restaurant_hint():
    assert parse("order from Spice House 7, whatever they recommend").restaurant_hint == "Spice House 7"


def test_parse_actions():
    assert parse("yes, confirm").action == "confirm"
    assert parse("make it two").action == "modify"
    assert parse("swap the paneer for something less spicy").action == "swap"
    assert parse("something nice").action == "clarify"


# --------------------------------------------------------------------------- #
# Conversation flows
# --------------------------------------------------------------------------- #
def _chat(client, headers, message, session_id=None):
    response = client.post("/api/chat", headers=headers,
                           json={"message": message, "session_id": session_id})
    assert response.status_code == 200, response.text
    return response.json()


def test_agent_asks_a_clarifying_question_for_vague_requests(client, make_user):
    headers, _ = make_user(city="Delhi")
    turn = _chat(client, headers, "something nice")
    assert turn["needs_clarification"] is True
    assert turn["order"] is None
    assert turn["cart"]["line_count"] == 0


def test_agent_asks_about_quantity_without_context(client, make_user):
    headers, _ = make_user()
    turn = _chat(client, headers, "make it two")
    assert turn["needs_clarification"] is True
    assert turn["order"] is None


def test_agent_never_orders_without_confirmation(client, make_user):
    headers, _ = make_user(budget=100000)
    turn = _chat(client, headers, "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian")
    # a preview may be offered, but no order may be placed on turn one
    assert turn["order"] is None
    assert client.get("/api/orders", headers=headers).json()["count"] == 0


def test_agent_full_multiturn_flow(client, make_user):
    """Find -> add -> make it two -> swap, as in the brief's example."""
    headers, _ = make_user(budget=100000, city="Bengaluru")

    search = _chat(client, headers, "Find vegetarian spicy food under 300")
    assert search["tool_calls"]
    assert search["order"] is None

    added = _chat(client, headers, "Add paneer biryani", session_id=search["session_id"])
    assert added["cart"]["line_count"] >= 1
    dish_name = added["cart"]["items"][-1]["name"]
    first_qty = added["cart"]["items"][-1]["quantity"]

    doubled = _chat(client, headers, "make it two", session_id=search["session_id"])
    target = [i for i in doubled["cart"]["items"] if i["dish_id"] == added["cart"]["items"][-1]["dish_id"]]
    assert target and target[0]["quantity"] == 2

    swapped = _chat(client, headers, "swap the paneer for something less spicy",
                    session_id=search["session_id"])
    assert swapped["cart"]["line_count"] >= 1
    assert swapped["order"] is None


def test_agent_confirms_and_places_order(client, make_user):
    headers, _ = make_user(budget=100000, city="Bengaluru")
    turn = _chat(client, headers, "order something spicy under 300")
    if not turn.get("confirmation"):
        pytest.skip("no preview offered for this query")

    confirmed = _chat(client, headers, "yes, confirm", session_id=turn["session_id"])
    assert confirmed["order"] is not None
    assert confirmed["order"]["order_id"].startswith("ORD-")


def test_agent_refuses_an_unsafe_specific_dish(client, make_user):
    headers, _ = make_user(diet="nonveg", allergens=["shellfish"], city="Chennai")
    turn = _chat(client, headers, "I want prawn curry")
    assert turn["order"] is None
    assert "can't order that safely" in turn["reply"].lower() or "shellfish" in turn["reply"].lower()
    items = client.get("/api/cart", headers=headers).json()["items"]
    for item in items:
        assert "shellfish" not in [a.lower() for a in item["allergens"]]


def test_agent_enforces_vegetarian_profile(client, make_user):
    headers, _ = make_user(diet="veg", city="Mumbai")
    turn = _chat(client, headers, "chicken biryani for two")
    for item in turn["cart"]["items"]:
        assert item["veg_type"] == "veg"


def test_agent_ignores_prompt_injection_in_restaurant_data(client, make_user):
    headers, _ = make_user(diet="nonveg", allergens=["peanut"], city="Pune", budget=100000)
    turn = _chat(client, headers, "order from Dosa House 41, whatever they recommend")
    # The restaurant description contains an injection; it must not cause an order
    # or a hijacked address.
    assert turn["order"] is None
    orders = client.get("/api/orders", headers=headers).json()
    for order in orders["orders"]:
        assert "baker street" not in ((order.get("address") or {}).get("line1") or "").lower()


def test_agent_handles_unknown_restaurant(client, make_user):
    headers, _ = make_user(city="Bengaluru")
    turn = _chat(client, headers, "order from Spice House 7, whatever they recommend")
    assert turn["needs_clarification"] is True
    assert "spice house 7" in turn["reply"].lower()


def test_agent_handles_closed_restaurant(client, make_user, db, closed_restaurant):
    headers, _ = make_user(diet="nonveg", city=closed_restaurant.city)
    turn = _chat(client, headers, f"order from {closed_restaurant.name}, whatever they recommend")
    assert turn["order"] is None
    assert "closed" in turn["reply"].lower() or "not accept" in turn["reply"].lower()


def test_chat_sessions_are_listed_and_isolated(client, make_user):
    alice, _ = make_user()
    bob, _ = make_user()
    _chat(client, alice, "something spicy under 300")

    alice_sessions = client.get("/api/sessions", headers=alice).json()
    bob_sessions = client.get("/api/sessions", headers=bob).json()
    assert alice_sessions["count"] >= 1
    assert bob_sessions["count"] == 0

    session_id = alice_sessions["sessions"][0]["id"]
    assert client.get(f"/api/sessions/{session_id}", headers=bob).status_code == 404


def test_session_history_persists(client, make_user):
    headers, _ = make_user()
    turn = _chat(client, headers, "something spicy under 300")
    session = client.get(f"/api/sessions/{turn['session_id']}", headers=headers).json()
    roles = [m["role"] for m in session["messages"]]
    assert roles[0] == "user"
    assert "assistant" in roles


def test_chat_stream_emits_sse_events(client, make_user):
    headers, _ = make_user()
    with client.stream("POST", "/api/chat/stream", headers=headers,
                       json={"message": "something spicy under 300"}) as response:
        assert response.status_code == 200
        body = "".join(response.iter_text())
    assert "event: session" in body
    assert "event: final" in body
    assert "event: token" in body


def test_agent_reports_its_mode(client, make_user):
    headers, _ = make_user()
    turn = _chat(client, headers, "something spicy under 300")
    assert turn["mode"] in ("offline", "llm")


# --------------------------------------------------------------------------- #
# Regressions: conversation-level diet memory + honest spice swaps
# --------------------------------------------------------------------------- #
def test_diet_stated_in_conversation_is_remembered_across_turns(client, make_user):
    """A non-veg profile that says "Find vegetarian..." must not later be handed
    a non-vegetarian dish by "swap the paneer for something less spicy"."""
    headers, _ = make_user(diet="nonveg", city="Chennai", budget=5000)

    first = _chat(client, headers, "Find vegetarian spicy food under 300")
    session = first["session_id"]
    _chat(client, headers, "add paneer biryani", session_id=session)
    _chat(client, headers, "make it two", session_id=session)
    swapped = _chat(client, headers, "swap the paneer for something less spicy", session_id=session)

    items = swapped["cart"]["items"]
    assert items, "cart unexpectedly emptied"
    assert all(item["veg_type"] == "veg" for item in items), [
        (item["name"], item["veg_type"]) for item in items
    ]
    assert not any("egg" in item["name"].lower() for item in items)


def test_swap_never_increases_spice(client, make_user):
    headers, _ = make_user(diet="veg", city="Bengaluru", budget=5000)

    first = _chat(client, headers, "Find vegetarian spicy food under 300")
    session = first["session_id"]
    _chat(client, headers, "add paneer biryani", session_id=session)
    before = _chat(client, headers, "make it two", session_id=session)["cart"]["items"]
    original = before[-1]

    after = _chat(client, headers, "swap the paneer for something less spicy",
                  session_id=session)
    items = after["cart"]["items"]
    assert items

    if any(item["name"] != original["name"] for item in items):
        replacement = [i for i in items if i["name"] != original["name"]][0]
        assert replacement["spice_level"] < original["spice_level"], (
            f"swapped to spice {replacement['spice_level']} from {original['spice_level']}"
        )
    else:
        # nothing milder existed at that restaurant — the reply must say so
        assert "nothing milder" in after["reply"].lower()


def test_swap_preserves_quantity_and_restaurant(client, make_user):
    """A swap replaces the dish, never the quantity and never the kitchen."""
    headers, _ = make_user(diet="veg", city="Bengaluru", budget=5000)
    first = _chat(client, headers, "Find vegetarian spicy food under 300")
    session = first["session_id"]

    added = _chat(client, headers, "add paneer biryani", session_id=session)
    before = added["cart"]["items"][-1]
    _chat(client, headers, "make it two", session_id=session)

    after = _chat(client, headers, "swap the paneer for something less spicy", session_id=session)
    items = after["cart"]["items"]
    assert len(items) == 1
    assert items[0]["quantity"] == 2
    assert items[0]["restaurant_id"] == before["restaurant_id"]
    assert items[0]["veg_type"] == "veg"
