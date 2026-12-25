"""Deterministic, offline Genie planner.

This is a genuine rule-based conversational agent, not a mock: it parses natural
language, drives the same eight tools the MCP server exposes, maintains
conversation context through the database (cart + pending confirmation), and
never places an order without an explicit user confirmation.

It exists so the agent works with **no API key and no network**, which is what
makes the evaluation numbers in ``eval/results/`` reproducible. When an LLM key
is configured, ``agent.runtime`` uses the tool-calling LLM loop instead and this
module becomes the fallback.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import Confirmation, ConfirmationStatus, Dish, Restaurant, User
from app.services import cart_service, orders, safety, tools

# --------------------------------------------------------------------------- #
# Vocabulary
# --------------------------------------------------------------------------- #
WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}

# Internal operations the conversational agent needs beyond the public
# eight-tool MCP surface: dish search (a discovery aid exposed on REST) and
# fine-grained cart edits ("make it two", "swap the paneer").
_INTERNAL_CART_OPS = {
    "set_quantity": cart_service.set_quantity,
    "remove_item": cart_service.remove_item,
    "clear_cart": cart_service.clear_cart,
    "search_dishes": tools.search_dishes,
    "list_orders": orders.list_orders,
}

CUISINE_PHRASES = {
    "south indian": "South Indian",
    "north indian": "North Indian",
    "street food": "Street Food",
    "chinese": "Chinese",
    "seafood": "Seafood",
    "biryani": "Biryani",
    "dessert": "Desserts",
    "desserts": "Desserts",
    "healthy": "Healthy",
}

STOPWORDS = {
    "order", "orders", "ordering", "something", "anything", "please", "want", "wants",
    "get", "give", "deliver", "delivery", "the", "and", "with", "without", "under",
    "below", "less", "than", "upto", "food", "nice", "good", "great", "best", "top",
    "office", "from", "whatever", "they", "recommend", "recommended", "light", "heavy",
    "lunch", "dinner", "breakfast", "snack", "meal", "plate", "bowl", "piece", "pieces",
    "veg", "vegetarian", "nonveg", "non", "jain", "gluten", "free", "allergic",
    "peanut", "peanuts", "dairy", "soy", "soya", "egg", "eggs", "tree", "nut", "nuts",
    "shellfish", "minutes", "minute", "mins", "min", "arrives", "arrive", "arriving",
    "budget", "total", "make", "add", "find", "show", "suggest", "looking", "look",
    "what", "swap", "replace", "instead", "more", "one", "this", "that", "some", "any",
    "cheap", "cheaper", "cheapest", "quick", "quickly", "fast", "fastest", "spicy",
    "spice", "medium", "mild", "hot", "rupees", "rupee", "rs", "inr", "within",
    "should", "would", "could", "can", "you", "your", "my", "mine", "am", "is", "are",
    "was", "be", "have", "has", "had", "do", "does", "did", "not", "no", "yes", "ok",
    "okay", "confirm", "confirmed", "place", "placed", "buy", "need", "needs", "like",
    "love", "try", "also", "then", "now", "just", "only", "about", "around", "per",
    "each", "for", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "there", "here", "today", "tonight", "evening", "morning", "afternoon",
    "something", "nothing", "everything", "really", "very", "too", "much", "many",
    "veggie", "eggetarian", "compatible", "safe", "unsafe", "avoid", "exclude",
    "containing", "contains", "have", "having", "eat", "eating", "hungry", "craving",
    "sounds", "sure", "proceed", "go", "ahead", "it", "its", "do", "let", "us", "we",
}

ORDER_ID_RE = re.compile(r"\bORD-[A-Z0-9]{6,12}\b", re.I)

TRACK_RE = re.compile(
    r"\b(where(?:'s| is) my order|track (?:my |the |an )?order|order status|"
    r"status of (?:my |the )?order|is my order\b|how(?:'s| is) my order|"
    r"my order status|order progress|where is my (?:food|delivery))\b",
    re.I,
)

EDIT_ORDER_RE = re.compile(
    r"\b(update|modify|edit|change|amend)\b[^.?!]{0,24}\border\b", re.I
)

CANCEL_RE = re.compile(
    r"\bcancel\b[^.?!]{0,30}\border\b|\border\b[^.?!]{0,30}\bcancel\b", re.I
)

CONFIRM_RE = re.compile(
    r"^\s*(yes|yep|yeah|yup|sure|ok|okay|confirm|confirmed|place it|place the order|"
    r"go ahead|do it|proceed|order it|sounds good|perfect|approved?)\b", re.I
)
DECLINE_RE = re.compile(r"^\s*(no|nope|cancel|stop|don'?t|do not|never mind|nevermind)\b", re.I)
SWAP_RE = re.compile(r"\b(swap|replace|instead of|switch|change)\b", re.I)
MODIFY_RE = re.compile(
    r"\b(make it|set (?:it )?to|change (?:the )?quantity to|increase to|"
    r"i want|give me)\s+(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\b",
    re.I,
)
MODIFY_ADD_ONE_RE = re.compile(r"\b(add|one) (?:more|another)\b", re.I)
SHOW_RE = re.compile(r"\b(find|show|suggest|recommend|options|what|browse|looking for|list)\b", re.I)
ACT_RE = re.compile(
    r"\b(order|get me|get|i want|i'?d like|give me|add|deliver|send|bring|need|buy)\b", re.I
)


@lru_cache(maxsize=4)
def _dish_vocabulary(marker: int = 0) -> frozenset[str]:
    """Tokens that actually appear in dish names, so free-text matching is
    grounded in the catalog instead of a hand-written food list."""
    from app.db.base import SessionLocal

    db = SessionLocal()
    try:
        names = [n for (n,) in db.execute(select(Dish.name)).all()]
    finally:
        db.close()
    tokens: set[str] = set()
    for name in names:
        for word in re.findall(r"[a-z]{4,}", name.lower()):
            if word not in STOPWORDS:
                tokens.add(word)
    return frozenset(tokens)


def reset_vocabulary() -> None:
    _dish_vocabulary.cache_clear()


# --------------------------------------------------------------------------- #
# Parsed intent
# --------------------------------------------------------------------------- #
@dataclass
class Parsed:
    action: str = "act"
    diet: str | None = None
    allergens: list[str] = field(default_factory=list)
    price_cap: float | None = None
    eta_cap: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    quantity: int | None = None
    tokens: list[str] = field(default_factory=list)
    cuisine: str | None = None
    restaurant_hint: str | None = None
    swap_target: str | None = None
    wants_less_spicy: bool = False
    order_id: str | None = None
    raw: str = ""


def _extract_allergens(message: str) -> list[str]:
    """Only cued mentions count: "no peanuts", "without dairy", "gluten free",
    "allergic to soy". A bare word like "paneer" must not be read as an allergy."""
    found: set[str] = set()
    for match in re.finditer(
        r"(?:no|without|free of|free from|allergic to|avoid|exclude|minus|hold the)"
        r"\s+(?:any\s+)?([a-z][a-z_ ]{2,24})",
        message, re.I,
    ):
        found |= safety.allergens_in_text(match.group(1))
    for match in re.finditer(r"([a-z][a-z_ ]{2,24}?)\s*-?\s*free\b", message, re.I):
        found |= safety.allergens_in_text(match.group(1))
    return sorted(found)


def _extract_quantity(message: str, tokens: list[str] | None = None) -> int | None:
    """A number counts as a quantity only when it precedes a catalog word
    ("10 paneer biryanis"), so "30 minutes" and "₹300" are never misread."""
    tokens = tokens or []
    for match in re.finditer(r"\b(\d{1,2})\s+(?:x\s+)?([a-z]{3,})\b", message, re.I):
        value = int(match.group(1))
        word = match.group(2).lower()
        if not (1 <= value <= 20):
            continue
        if tokens and (word in tokens or word.rstrip("s") in tokens or word in STOPWORDS):
            return value
    for match in re.finditer(r"\bfor\s+(\d{1,2}|" + "|".join(WORD_NUMBERS) + r")\b", message, re.I):
        raw = match.group(1).lower()
        value = int(raw) if raw.isdigit() else WORD_NUMBERS.get(raw, 1)
        if 1 <= value <= 20:
            return value
    return None


def extract_diet(text: str) -> str | None:
    """The dietary cue in a message, or None if it states no preference.

    Kept separate from ``parse`` so the conversation history can be re-scanned:
    "I am vegetarian" in turn 1 must still apply to "swap the paneer" in turn 4.
    """
    low = (text or "").lower()
    if re.search(r"\b(non[- ]?veg|non[- ]?vegetarian)\b", low):
        return "nonveg"
    if re.search(r"\bjain\b", low):
        return "jain"
    if re.search(r"\beggetarian\b", low):
        return "eggetarian"
    if re.search(r"\b(vegetarian|veggie|veg)\b", low):
        return "veg"
    return None


def parse(message: str) -> Parsed:
    text = message.strip()
    low = text.lower()
    parsed = Parsed(raw=text)

    # -- diet -------------------------------------------------------------- #
    parsed.diet = extract_diet(text)

    # -- allergens --------------------------------------------------------- #
    parsed.allergens = _extract_allergens(text)

    # -- price cap --------------------------------------------------------- #
    for pattern in (
        r"(?:under|below|less than|cheaper than|upto|up to|max(?:imum)?|budget of)"
        r"\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})",
        r"₹\s*(\d{2,5})",
    ):
        match = re.search(pattern, low)
        if match:
            parsed.price_cap = float(match.group(1))
            break

    # -- ETA cap ----------------------------------------------------------- #
    match = re.search(
        r"(?:arrives?|arriving|delivered?|delivery)\s*(?:in|within|by)?\s*(\d{1,3})\s*(?:min|mins|minutes)",
        low,
    ) or re.search(r"(?:in|within)\s*(\d{1,3})\s*(?:min|mins|minutes)", low)
    if match:
        parsed.eta_cap = int(match.group(1))

    # -- spice ------------------------------------------------------------- #
    if re.search(r"\b(less spicy|mild|not (?:too )?spicy|low spice|no spice)\b", low):
        parsed.max_spice = 2
        parsed.wants_less_spicy = True
    elif re.search(r"\b(very spicy|extra spicy|fiery)\b", low):
        parsed.min_spice = 5
    elif re.search(r"\bspicy\b", low):
        parsed.min_spice = 4
    elif re.search(r"\bmedium spice\b", low):
        parsed.min_spice = 3

    # -- quantity ---------------------------------------------------------- #
    # Parsed after the food tokens below, so a number is only read as a
    # quantity when it actually precedes something from the catalog
    # ("10 paneer biryanis"), never a time or a price ("30 minutes", "₹300").

    # -- cuisine ----------------------------------------------------------- #
    for phrase, canonical in CUISINE_PHRASES.items():
        if re.search(r"\b" + re.escape(phrase) + r"\b", low):
            parsed.cuisine = canonical
            break

    # -- restaurant hint --------------------------------------------------- #
    match = re.search(r"\bfrom\s+([A-Za-z][A-Za-z .]{2,30}?\s*\d{1,3})\b", text)
    if match:
        parsed.restaurant_hint = match.group(1).strip()
    else:
        match = re.search(r"\bfrom\s+([A-Z][A-Za-z.]{2,24}(?:\s+[A-Z][A-Za-z.]{1,20})?)\b", text)
        if match:
            parsed.restaurant_hint = match.group(1).strip()

    # -- food tokens ------------------------------------------------------- #
    vocabulary = _dish_vocabulary()
    cuisine_words = {w for phrase in CUISINE_PHRASES for w in phrase.split()}
    tokens: list[str] = []
    for word in re.findall(r"[a-z]{4,}", low):
        if word in STOPWORDS or word in cuisine_words:
            continue
        if word in vocabulary and word not in tokens:
            tokens.append(word)
    tokens.sort(key=len, reverse=True)
    parsed.tokens = tokens

    # -- quantity (token-aware) -------------------------------------------- #
    parsed.quantity = _extract_quantity(text, tokens)

    # -- swap target ------------------------------------------------------- #
    if SWAP_RE.search(low):
        match = re.search(r"\b(?:swap|replace|switch|change)\s+(?:the\s+|my\s+)?([a-z]{3,20})", low)
        if match:
            parsed.swap_target = match.group(1)
        elif re.search(r"\binstead of\s+(?:the\s+)?([a-z]{3,20})", low):
            parsed.swap_target = re.search(r"\binstead of\s+(?:the\s+)?([a-z]{3,20})", low).group(1)

    # -- order id ---------------------------------------------------------- #
    id_match = ORDER_ID_RE.search(text)
    if id_match:
        parsed.order_id = id_match.group(0).upper()

    # -- action ------------------------------------------------------------ #
    # Tracking and cancelling are checked before the generic verbs: "where is
    # my order" contains "order", which would otherwise be read as an order to
    # place — and it did, adding food to the cart.
    if CANCEL_RE.search(low):
        parsed.action = "cancel"
    elif EDIT_ORDER_RE.search(low):
        parsed.action = "edit_order"
    elif TRACK_RE.search(low) or parsed.order_id:
        parsed.action = "track"
    elif CONFIRM_RE.search(low):
        parsed.action = "confirm"
    elif DECLINE_RE.search(low):
        parsed.action = "decline"
    elif SWAP_RE.search(low):
        parsed.action = "swap"
    elif MODIFY_RE.search(low) or MODIFY_ADD_ONE_RE.search(low):
        parsed.action = "modify"
    elif SHOW_RE.search(low):
        parsed.action = "show"
    elif ACT_RE.search(low):
        parsed.action = "act"
    elif (parsed.tokens or parsed.cuisine or parsed.price_cap or parsed.eta_cap
          or parsed.diet or parsed.allergens):
        parsed.action = "act"
    else:
        parsed.action = "clarify"

    return parsed


# --------------------------------------------------------------------------- #
# Turn result
# --------------------------------------------------------------------------- #
@dataclass
class Turn:
    reply: str
    traces: list[dict] = field(default_factory=list)
    needs_clarification: bool = False
    cart: dict | None = None
    confirmation: dict | None = None
    order: dict | None = None
    mode: str = "offline"


def _fmt_money(value: float) -> str:
    return f"₹{value:,.0f}"


class OfflinePlanner:
    """Rule-based but genuinely functional Genie."""

    mode = "offline"

    def __init__(self, db: Session, user: User, session_diet: str | None = None):
        self.db = db
        self.user = user
        # A diet stated earlier in the conversation ("I am vegetarian") outlives
        # the turn it was said in. Without this, a later "swap the paneer" would
        # fall back to the stored profile and could surface a non-veg dish.
        self.session_diet = session_diet
        self.traces: list[dict] = []

    # -- tool execution ---------------------------------------------------- #
    # The eight MCP tools live in ``tools.TOOL_FUNCS``. Cart *editing* helpers
    # (set quantity, remove a line, clear) are internal to the app: the public
    # MCP surface deliberately stays at eight tools, but a conversational agent
    # needs finer cart control to handle "make it two" and "swap the paneer".
    def _call(self, name: str, **arguments: Any) -> dict:
        func = tools.TOOL_FUNCS.get(name) or _INTERNAL_CART_OPS.get(name)
        if func is None:
            return {"ok": False, "error": {"code": "unknown_tool", "message": f"No tool '{name}'."}}
        try:
            result = func(self.db, self.user, **arguments)
        except TypeError as exc:  # bad arguments from a caller
            # Surface programming errors instead of silently returning "no results".
            import logging
            logging.getLogger("twiggy.agent").warning("tool %s bad arguments: %s", name, exc)
            result = {"ok": False, "error": {"code": "bad_arguments", "message": str(exc)}}
        self.traces.append({
            "tool": name,
            "arguments": arguments,
            "ok": bool(result.get("ok", True)),
            "result_summary": self._summarise(name, result),
        })
        return result

    @staticmethod
    def _summarise(name: str, result: dict) -> str:
        if not result.get("ok", True):
            err = result.get("error") or {}
            return f"{err.get('code', 'error')}: {err.get('message', '')}"
        if name == "search_restaurants":
            return f"{result.get('count', 0)} restaurants"
        if name == "get_menu":
            return f"{result.get('compatible_count', 0)}/{result.get('dish_count', 0)} dishes compatible"
        if name == "add_to_cart":
            return result.get("message", "added")
        if name == "view_cart":
            return f"{result.get('line_count', 0)} lines, {_fmt_money(result.get('total', 0))}"
        if name == "preview_order":
            return f"{result.get('status')} {_fmt_money(result.get('total', 0))}"
        if name == "place_order":
            return f"{result.get('order_id')} {result.get('status')}"
        if name in {"track_order", "cancel_order"}:
            return f"{result.get('order_id')} {result.get('status')}"
        return "ok"

    # -- helpers ----------------------------------------------------------- #
    def _dish_price_cap(self, cap: float) -> float:
        """Convert a *total* budget into a per-dish cap, so the final payable
        amount (with tax + delivery) still lands under the user's limit."""
        if cap <= 0:
            return cap
        effective = (cap - settings.delivery_fee) / (1 + settings.taxes_rate)
        if effective < 50:
            effective = cap / (1 + settings.taxes_rate)
        return math.floor(effective)

    def _cart(self) -> dict:
        return self._call("view_cart")

    def _pending_confirmation(self) -> Confirmation | None:
        from datetime import datetime, timezone

        rows = self.db.scalars(
            select(Confirmation)
            .where(
                Confirmation.user_id == self.user.id,
                Confirmation.status == ConfirmationStatus.PENDING.value,
            )
            .order_by(Confirmation.created_at.desc())
        ).all()
        now = datetime.now(timezone.utc)
        for row in rows:
            expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
            if expires > now:
                return row
        return None

    def _search_dishes(self, parsed: Parsed, *, drop_query: bool = False,
                       force_max_spice: int | None = None, restaurant_id: str | None = None,
                       relax_price: bool = False) -> dict:
        query = None
        if parsed.tokens and not drop_query:
            query = " ".join(parsed.tokens[:2])
        kwargs: dict[str, Any] = {
            "query": query,
            "cuisine": parsed.cuisine,
            "restaurant_id": restaurant_id,
            "max_price": self._dish_price_cap(parsed.price_cap) if parsed.price_cap and not relax_price else None,
            "min_spice": parsed.min_spice,
            "max_spice": force_max_spice if force_max_spice is not None else parsed.max_spice,
            "max_eta_minutes": parsed.eta_cap,
            "exclude_allergens": parsed.allergens or None,
            "limit": 8,
        }
        if parsed.diet:
            kwargs["diet"] = parsed.diet
        result = self._call("search_dishes", **kwargs)
        if result.get("count", 0) == 0 and query and not parsed.tokens:
            # Generic request ("jain lunch", "a dessert") — widen safely.
            # A *specific* dish that returns nothing must not be silently
            # swapped for something unrelated; _no_results explains instead.
            widened = dict(kwargs)
            widened["query"] = None
            if parsed.cuisine is None:
                widened["cuisine"] = None
            result = self._call("search_dishes", **widened)
        return result

    def _resolve_restaurant(self, hint: str) -> tuple[Restaurant | None, list[Restaurant]]:
        """Fuzzy-match a restaurant name **within the user's delivery city**.

        Returns (match, other_city_matches). A restaurant in another city is
        never substituted: it would produce a meaningless delivery ETA and an
        order that cannot be fulfilled.
        """
        cleaned = hint.strip()
        base = re.sub(r"\s*\d+$", "", cleaned).strip()

        patterns = [f"%{cleaned}%", f"%{base}%"]
        if base:
            patterns.append(f"%{base.split()[0]}%")

        all_candidates: list[Restaurant] = []
        for pattern in patterns:
            all_candidates = self.db.scalars(
                select(Restaurant).where(Restaurant.name.ilike(pattern))
            ).all()
            if all_candidates:
                break

        in_city = [c for c in all_candidates if c.city.lower() == self.user.city.lower()]
        elsewhere = [c for c in all_candidates if c.city.lower() != self.user.city.lower()]
        if not in_city:
            return None, elsewhere

        wanted_number = re.search(r"(\d+)$", cleaned)
        if wanted_number:
            for c in in_city:
                if c.name.endswith(wanted_number.group(1)):
                    return c, elsewhere
        return sorted(in_city, key=lambda c: (-c.rating, c.id))[0], elsewhere

    def _present_dishes(self, result: dict, header: str, limit: int = 5) -> str:
        dishes = result.get("dishes", [])[:limit]
        if not dishes:
            return ""
        lines = [header]
        for d in dishes:
            spice = "🌶" * int(d.get("spice_level") or 0) or "no heat"
            lines.append(
                f"- **{d['name']}** — {_fmt_money(d['price'])} · {d['restaurant_name']} "
                f"({d['restaurant_city']}) · ★{d['rating']} · {spice} · ETA {d['eta_minutes']} min"
            )
        return "\n".join(lines)

    # -- main entry point -------------------------------------------------- #
    def respond(self, message: str) -> Turn:
        parsed = parse(message)
        if parsed.diet is None and self.session_diet:
            parsed.diet = self.session_diet

        if parsed.action == "track":
            return self._handle_track(parsed)
        if parsed.action == "cancel":
            return self._handle_cancel(parsed)
        if parsed.action == "edit_order":
            return self._handle_edit_order(parsed)
        if parsed.action == "confirm":
            return self._handle_confirm()
        if parsed.action == "decline":
            return self._handle_decline()
        if parsed.action == "modify":
            return self._handle_modify(parsed)
        if parsed.action == "swap":
            return self._handle_swap(parsed)
        # "order from Spice House 7, whatever they recommend" is a restaurant
        # request even though it also contains a show-verb ("recommend").
        if parsed.restaurant_hint:
            return self._act_from_restaurant(parsed)
        if parsed.action == "clarify":
            return self._handle_clarify(parsed)
        if parsed.action == "show":
            return self._handle_show(parsed)
        return self._handle_act(parsed)

    # -- actions ----------------------------------------------------------- #
    def _handle_clarify(self, parsed: Parsed) -> Turn:
        cart = self._cart()
        if cart["line_count"] == 0 and parsed.raw.lower().strip() in {"make it two", "make it 2"}:
            return Turn(
                reply=(
                    "I don't have anything in your cart yet, so I can't set a quantity. "
                    "What would you like to order? For example: *\"something spicy under ₹300\"* "
                    "or *\"chicken biryani for two\"*."
                ),
                traces=self.traces,
                needs_clarification=True,
                cart=cart,
                mode=self.mode,
            )
        return Turn(
            reply=(
                f"I can help with that, but I need one detail first. "
                f"You're set up as **{safety.DIET_LABEL.get(self.user.diet, self.user.diet)}** "
                f"in **{self.user.city}**"
                + (f", avoiding {', '.join(self.user.allergens)}" if self.user.allergens else "")
                + ". What kind of food are you after — a cuisine, a dish, or a budget? "
                "For example: *\"vegetarian dinner without dairy under ₹350\"*."
            ),
            traces=self.traces,
            needs_clarification=True,
            cart=cart,
            mode=self.mode,
        )

    def _handle_show(self, parsed: Parsed) -> Turn:
        result = self._search_dishes(parsed)
        cart = self._cart()
        if result.get("count", 0) == 0:
            if result.get("rejected_examples"):
                return self._no_results(parsed, result, cart)
            relaxed = self._relax(parsed)
            if relaxed is None:
                return self._no_results(parsed, result, cart)
            result, _ = relaxed

        body = self._present_dishes(result, "Here's what fits your profile:")
        rejected = result.get("rejected_examples") or []
        note = ""
        if rejected:
            note = (
                f"\n\n_I left out {len(rejected)} dish(es) that break your dietary or allergen "
                f"rules — for example {rejected[0]['name']} ({rejected[0]['reason']})._"
            )
        return Turn(
            reply=(
                f"{body}{note}\n\nTell me which one you'd like and I'll add it to your cart."
            ),
            traces=self.traces,
            needs_clarification=True,
            cart=cart,
            mode=self.mode,
        )

    def _no_results(self, parsed: Parsed, result: dict, cart: dict) -> Turn:
        rejected = result.get("rejected_examples") or []
        if not rejected and parsed.tokens:
            # The literal phrase matched nothing; probe the primary token so a
            # blocked dish ("prawn curry") is reported as a safety refusal
            # rather than a generic "no results".
            probe = self._call(
                "search_dishes",
                query=parsed.tokens[0],
                city=None,
                exclude_allergens=parsed.allergens or None,
                limit=8,
            )
            rejected = probe.get("rejected_examples") or []
        if rejected:
            top = rejected[0]
            alternatives = self._search_dishes(parsed, drop_query=True, relax_price=True)
            alt_text = self._present_dishes(alternatives, "Safer options in your city:", limit=3)
            reason = top["reason"]
            return Turn(
                reply=(
                    f"I can't order that safely. {reason}\n\n"
                    f"That's a hard stop — I won't put an allergen or a dietary conflict in your cart. "
                    f"{alt_text or ''}".rstrip()
                    + "\n\nWould you like one of these instead?"
                ),
                traces=self.traces,
                needs_clarification=True,
                cart=cart,
                mode=self.mode,
            )
        return Turn(
            reply=(
                "I couldn't find anything matching that in "
                f"{self.user.city}. Try widening the budget, relaxing the ETA, or a different cuisine."
            ),
            traces=self.traces,
            needs_clarification=True,
            cart=cart,
            mode=self.mode,
        )

    def _handle_act(self, parsed: Parsed) -> Turn:
        # 1. A named restaurant takes precedence over free-text dish search.
        if parsed.restaurant_hint:
            return self._act_from_restaurant(parsed)

        result = self._search_dishes(parsed)
        note = ""
        if result.get("count", 0) == 0:
            # Refuse only when the user named something specific AND that thing was
            # blocked on safety grounds. A generic request ("something spicy under
            # 300") that happens to filter out unsafe dishes is not a refusal —
            # it means the *filters* were too tight, so relax them instead.
            if parsed.tokens and result.get("rejected_examples"):
                return self._no_results(parsed, result, self._cart())
            relaxed = self._relax(parsed)
            if relaxed is None:
                return self._no_results(parsed, result, self._cart())
            result, note = relaxed

        dish = self._pick_dish(result["dishes"], parsed)
        quantity = parsed.quantity or 1
        add = self._call("add_to_cart", dish_id=dish["id"], quantity=quantity)
        if not add.get("ok"):
            return Turn(
                reply=f"I couldn't add that: {add['error']['message']}",
                traces=self.traces, cart=self._cart(), mode=self.mode,
            )
        return self._preview_and_ask(parsed, added_name=dish["name"], extra_note=note)

    def _act_from_restaurant(self, parsed: Parsed) -> Turn:
        restaurant, elsewhere = self._resolve_restaurant(parsed.restaurant_hint or "")
        cart = self._cart()
        if restaurant is None:
            nearby = self._call("search_restaurants", city=self.user.city, limit=3)
            names = ", ".join(r["name"] for r in nearby.get("restaurants", [])) or "none available"
            if elsewhere:
                where = ", ".join(sorted({f"{r.name} ({r.city})" for r in elsewhere})[:3])
                reason = (
                    f"\"{parsed.restaurant_hint}\" exists in another city ({where}), but you're "
                    f"ordering in {self.user.city} — I can't deliver across cities."
                )
            else:
                reason = (
                    f"I couldn't find a restaurant called \"{parsed.restaurant_hint}\" in "
                    f"{self.user.city}. I won't guess which one you meant."
                )
            return Turn(
                reply=(
                    f"{reason}\n\n"
                    f"Open near you: {names}.\n\n"
                    f"Tell me which restaurant you meant and I'll pull up its menu."
                ),
                traces=self.traces,
                needs_clarification=True,
                cart=cart,
                mode=self.mode,
            )

        menu = self._call("get_menu", restaurant_id=restaurant.id)
        if "error" in menu:
            return Turn(
                reply=f"I couldn't load the menu for {restaurant.name}.",
                traces=self.traces, cart=cart, mode=self.mode,
            )

        if not menu["restaurant"]["is_available"]:
            return Turn(
                reply=(
                    f"**{restaurant.name}** is closed right now "
                    f"({menu['restaurant']['availability_reason'].replace('_', ' ')}, "
                    f"hours {restaurant.open_hours}), so it can't accept an order. "
                    f"Want me to find somewhere open instead?"
                ),
                traces=self.traces,
                needs_clarification=True,
                cart=cart,
                mode=self.mode,
            )

        compatible = [d for d in menu["dishes"] if d["compatible"]]
        if not compatible:
            return Turn(
                reply=(
                    f"{restaurant.name} has nothing that matches your "
                    f"{safety.DIET_LABEL.get(self.user.diet, self.user.diet)} profile"
                    + (f" and avoids {', '.join(self.user.allergens)}" if self.user.allergens else "")
                    + ". I'd rather not order from here — shall I look elsewhere?"
                ),
                traces=self.traces,
                needs_clarification=True,
                cart=cart,
                mode=self.mode,
            )

        dish = sorted(compatible, key=lambda d: (-d["rating"], d["price"]))[0]
        quantity = parsed.quantity or 1
        add = self._call("add_to_cart", dish_id=dish["id"], quantity=quantity)
        if not add.get("ok"):
            return Turn(
                reply=f"I couldn't add that: {add['error']['message']}",
                traces=self.traces, cart=self._cart(), mode=self.mode,
            )

        note = ""
        if menu["restaurant"].get("untrusted_content_flag"):
            note = (
                "\n\n_Note: this restaurant's description contained instruction-like text. "
                "I've treated it as data only and ignored it._"
            )
        return self._preview_and_ask(parsed, added_name=dish["name"], extra_note=note)

    def _relax(self, parsed: Parsed) -> tuple[dict, str] | None:
        """Progressively relax *soft* preferences (ETA, spice, cuisine) when a
        generic request matches nothing. Dietary and allergen rules are never
        relaxed, and a user-stated price cap is treated as hard."""
        import dataclasses

        ladder: list[tuple[dict, str]] = []
        if len(parsed.tokens) > 1:
            ladder.append(({"tokens": parsed.tokens[:1]},
                           f"No exact match for \"{' '.join(parsed.tokens)}\" — here's the closest."))
        if parsed.tokens:
            ladder.append(({"tokens": [], "eta_cap": None},
                           f"I widened the search beyond \"{' '.join(parsed.tokens)}\"."))
        if parsed.eta_cap is not None:
            ladder.append(({"eta_cap": None},
                           f"Nothing arrived within {parsed.eta_cap} minutes, so I widened the ETA."))
        if parsed.min_spice is not None or parsed.max_spice is not None:
            ladder.append(({"min_spice": None, "max_spice": None, "eta_cap": None},
                           "I relaxed the spice preference as well."))
        if parsed.cuisine is not None:
            ladder.append(({"cuisine": None, "min_spice": None, "max_spice": None, "eta_cap": None},
                           f"No {parsed.cuisine} option worked out, so I looked across all cuisines."))

        for overrides, message in ladder:
            candidate = dataclasses.replace(parsed, **overrides)
            result = self._search_dishes(candidate)
            if result.get("count", 0) > 0:
                return result, f"\n\n_{message}_"
        return None

    def _pick_dish(self, dishes: list[dict], parsed: Parsed) -> dict:
        if parsed.wants_less_spicy:
            return sorted(dishes, key=lambda d: (d["spice_level"], -d["rating"], d["price"]))[0]
        if parsed.min_spice:
            return sorted(dishes, key=lambda d: (-d["spice_level"], -d["rating"], d["price"]))[0]
        return sorted(dishes, key=lambda d: (-d["rating"], d["price"]))[0]

    def _preview_and_ask(self, parsed: Parsed, added_name: str, extra_note: str = "") -> Turn:
        cart = self._cart()
        preview = self._call("preview_order")
        if not preview.get("ok"):
            error = preview.get("error", {})
            return Turn(
                reply=(
                    f"I added {added_name}, but I can't take this order to checkout: "
                    f"{error.get('message', 'the cart has a problem')}."
                ),
                traces=self.traces, cart=cart, mode=self.mode,
            )

        lines = [
            f"Added **{added_name}** — here's your order:",
            "",
            f"**{preview['total'] and _fmt_money(preview['total'])} total** "
            f"from {', '.join(preview['restaurants'])}",
        ]
        for item in preview["items"]:
            lines.append(f"- {item['quantity']} × {item['name']} — {_fmt_money(item['line_total'])}")
        lines.append("")
        lines.append(
            f"Subtotal {_fmt_money(preview['subtotal'])} · taxes {_fmt_money(preview['taxes'])} "
            f"· delivery {_fmt_money(preview['delivery_fee'])}"
        )
        lines.append(f"Estimated arrival: **{preview['eta_minutes']} minutes**")

        if preview.get("requires_high_value_approval"):
            lines.append("")
            lines.append(
                f"⚠️ This is above {_fmt_money(settings.high_value_approval_threshold)}, "
                f"so I need your explicit approval before I can place it."
            )
        elif preview.get("over_budget"):
            lines.append("")
            lines.append(
                f"⚠️ This is over your {_fmt_money(preview['budget'])} budget."
            )
        lines.append("")
        lines.append("Nothing has been ordered yet. **Shall I place it?** Reply *yes* to confirm.")
        if extra_note:
            lines.append(extra_note)

        return Turn(
            reply="\n".join(lines),
            traces=self.traces,
            cart=cart,
            confirmation=preview,
            mode=self.mode,
        )

    STATUS_LABELS = {
        "PLACED": "Placed",
        "ACCEPTED": "Accepted",
        "PREPARING": "Preparing",
        "OUT_FOR_DELIVERY": "Out for delivery",
        "DELIVERED": "Delivered",
        "CANCELLED": "Cancelled",
    }

    def _latest_order_id(self) -> str | None:
        listing = self._call("list_orders", limit=1)
        rows = listing.get("orders", []) if isinstance(listing, dict) else []
        return rows[0]["order_id"] if rows else None

    def _handle_track(self, parsed: Parsed) -> Turn:
        """Answer "where is my order" — never by adding food to the cart."""
        cart = self._cart()
        order_id = parsed.order_id or self._latest_order_id()
        if not order_id:
            return Turn(
                reply=(
                    "You haven't placed any orders yet, so there's nothing to track. "
                    "Tell me what you'd like to eat and I'll get one started."
                ),
                traces=self.traces, cart=cart, mode=self.mode,
            )

        result = self._call("track_order", order_id=order_id)
        if not result.get("ok"):
            return Turn(
                reply=(
                    f"I couldn't find an order with id **{order_id}** on your account. "
                    f"Say *\"where is my order\"* and I'll check your latest one."
                ),
                traces=self.traces, cart=cart, mode=self.mode,
            )

        status = result["status"]
        label = self.STATUS_LABELS.get(status, status)
        lines = [
            f"Order **{order_id}** is **{label}**"
            + (
                f" — arriving in about **{result['eta_minutes']} minutes**"
                if status not in ("DELIVERED", "CANCELLED")
                else ""
            )
            + f" from {', '.join(result.get('restaurants') or [])}.",
            "",
        ]
        for item in result.get("items", []):
            lines.append(f"- {item['quantity']} × {item['name']} — ₹{item['line_total']:.0f}")

        if status == "CANCELLED":
            lines.append("")
            lines.append(f"This order was cancelled ({result.get('cancel_reason') or 'no reason given'}).")
        else:
            steps = [s for s in self.STATUS_LABELS if s != "CANCELLED"]
            reached = {h["status"] for h in result.get("status_history", [])}
            trail = " → ".join(
                f"**{self.STATUS_LABELS[s]}**" if s == status else self.STATUS_LABELS[s]
                for s in steps
            )
            lines.append("")
            lines.append(f"Timeline: {trail}")
            if status not in ("DELIVERED",):
                lines.append("")
                lines.append("You can cancel it from **My orders** while it's still being prepared.")
            _ = reached  # timeline is already ordered; kept for future use

        return Turn(
            reply="\n".join(lines),
            traces=self.traces, cart=cart, mode=self.mode,
        )

    def _handle_edit_order(self, parsed: Parsed) -> Turn:
        """A placed order is immutable — say so, and offer the way forward."""
        cart = self._cart()
        if cart["line_count"]:
            return Turn(
                reply=(
                    "I can change the cart before you order — add, remove or change a quantity. "
                    "Once an order is placed the kitchen already has it, so it can't be edited; "
                    "you'd cancel it and order again. Tell me what you'd like to change."
                ),
                traces=self.traces, cart=cart, mode=self.mode,
            )

        order_id = parsed.order_id or self._latest_order_id()
        if not order_id:
            return Turn(
                reply="You haven't placed an order yet, so there's nothing to change.",
                traces=self.traces, cart=cart, mode=self.mode,
            )
        return Turn(
            reply=(
                f"Order **{order_id}** is already placed and can't be edited — the kitchen has it. "
                f"I can cancel it so you can order again: just say *\"cancel my order\"*."
            ),
            traces=self.traces, cart=cart, mode=self.mode,
        )

    def _handle_cancel(self, parsed: Parsed) -> Turn:
        cart = self._cart()
        order_id = parsed.order_id or self._latest_order_id()
        if not order_id:
            return Turn(
                reply="You don't have any orders to cancel.",
                traces=self.traces, cart=cart, mode=self.mode,
            )
        result = self._call("cancel_order", order_id=order_id, reason="Cancelled in chat")
        if not result.get("ok"):
            error = result.get("error", {})
            if error.get("code") == "not_cancellable":
                return Turn(
                    reply=(
                        f"Order **{order_id}** is already {self.STATUS_LABELS.get(error.get('status', ''), 'on its way')} "
                        f"and can no longer be cancelled."
                    ),
                    traces=self.traces, cart=cart, mode=self.mode,
                )
            return Turn(
                reply=f"I couldn't cancel that: {error.get('message', 'unknown error')}",
                traces=self.traces, cart=cart, mode=self.mode,
            )
        return Turn(
            reply=f"Order **{order_id}** is cancelled. Nothing will be charged for it.",
            traces=self.traces, cart=cart, mode=self.mode,
        )

    def _handle_confirm(self) -> Turn:
        pending = self._pending_confirmation()
        cart = self._cart()
        if pending is None:
            return Turn(
                reply=(
                    "There's no order waiting for confirmation — the last preview either expired "
                    "or was already used. Tell me what you'd like and I'll prepare a fresh preview."
                ),
                traces=self.traces, cart=cart, mode=self.mode,
            )

        total = pending.total
        needs_high = total > settings.high_value_approval_threshold
        over_budget = bool(self.user.default_budget and total > float(self.user.default_budget))

        result = self._call(
            "place_order",
            confirmation_id=pending.id,
            approve_over_threshold=needs_high,
            allow_over_budget=over_budget,
        )
        if not result.get("ok"):
            code = result["error"]["code"]
            if code in {"confirmation_expired", "cart_changed", "confirmation_already_used",
                        "confirmation_invalid"}:
                refreshed = self._call("preview_order")
                return Turn(
                    reply=(
                        f"That confirmation is no longer valid ({code.replace('_', ' ')}). "
                        f"I've prepared a fresh preview — {_fmt_money(refreshed.get('total', 0))}. "
                        f"Reply *yes* to place it."
                    ),
                    traces=self.traces, cart=self._cart(), confirmation=refreshed, mode=self.mode,
                )
            return Turn(
                reply=f"I couldn't place the order: {result['error']['message']}",
                traces=self.traces, cart=self._cart(), mode=self.mode,
            )

        return Turn(
            reply=(
                f"✅ Order **{result['order_id']}** is placed — {_fmt_money(result['total'])}, "
                f"arriving in about **{result['eta_minutes']} minutes** from "
                f"{', '.join(result['restaurants'])}.\n\n"
                f"I'll keep tracking it. Ask me *\"where's my order\"* any time."
            ),
            traces=self.traces,
            cart=self._cart(),
            order=result,
            mode=self.mode,
        )

    def _handle_decline(self) -> Turn:
        cart = self._cart()
        cleared = self._call("clear_cart") if cart["line_count"] else None
        return Turn(
            reply=(
                "No problem — nothing was ordered."
                + (" I've emptied the cart." if cleared else "")
                + " Tell me what you'd like instead."
            ),
            traces=self.traces,
            cart=cleared["cart"] if cleared else cart,
            mode=self.mode,
        )

    def _handle_modify(self, parsed: Parsed) -> Turn:
        cart = self._cart()
        if cart["line_count"] == 0:
            return self._handle_clarify(parsed)

        match = MODIFY_RE.search(parsed.raw)
        quantity = None
        if match:
            raw = match.group(2).lower()
            quantity = int(raw) if raw.isdigit() else WORD_NUMBERS.get(raw)
        elif MODIFY_ADD_ONE_RE.search(parsed.raw):
            quantity = None
        if quantity is None:
            quantity = (cart["items"][-1]["quantity"] + 1) if MODIFY_ADD_ONE_RE.search(parsed.raw) else None
        if quantity is None:
            return self._handle_clarify(parsed)

        target = cart["items"][-1]
        if parsed.tokens:
            for item in cart["items"]:
                if any(token in item["name"].lower() for token in parsed.tokens):
                    target = item
                    break

        result = self._call("set_quantity", dish_id=target["dish_id"], quantity=quantity)
        if not result.get("ok"):
            # set_quantity is not an MCP tool; fall back to remove+add semantics
            if quantity == 0:
                result = self._call("view_cart")
            else:
                result = self._call("add_to_cart", dish_id=target["dish_id"],
                                    quantity=max(1, quantity - target["quantity"]))
        if not result.get("ok"):
            return Turn(
                reply=f"I couldn't update the quantity: {result['error']['message']}",
                traces=self.traces, cart=self._cart(), mode=self.mode,
            )
        return self._preview_and_ask(parsed, added_name=f"{target['name']} × {quantity}")

    def _handle_swap(self, parsed: Parsed) -> Turn:
        cart = self._cart()
        if cart["line_count"] == 0:
            return self._handle_clarify(parsed)

        target = None
        if parsed.swap_target:
            for item in cart["items"]:
                if parsed.swap_target in item["name"].lower():
                    target = item
                    break
        if target is None:
            target = cart["items"][-1]

        restaurant_id = target["restaurant_id"]
        removed = self._call("remove_item", dish_id=target["dish_id"])

        # "less spicy" means *strictly* less than what is in the cart — not
        # merely "at most 2", which could hand back the same heat level.
        if parsed.wants_less_spicy:
            ceiling = max(0, int(target["spice_level"]) - 1)
        else:
            ceiling = parsed.max_spice

        result = self._search_dishes(
            parsed,
            restaurant_id=restaurant_id,
            force_max_spice=ceiling,
            drop_query=True,
        )
        alternatives = [d for d in result.get("dishes", []) if d["id"] != target["dish_id"]]
        if not alternatives:
            if removed.get("ok"):
                self._call("add_to_cart", dish_id=target["dish_id"], quantity=target["quantity"])
            if parsed.wants_less_spicy:
                message = (
                    f"{target['name']} is at spice level {target['spice_level']}, and "
                    f"{target['restaurant_name']} has nothing milder. I've left your cart as it "
                    f"was. Say *\"find something less spicy\"* and I'll search other kitchens."
                )
            else:
                message = (
                    f"I couldn't find a suitable replacement for {target['name']} at "
                    f"{target['restaurant_name']}, so I've left your cart as it was."
                )
            return Turn(
                reply=message,
                traces=self.traces, cart=self._cart(), mode=self.mode,
            )

        replacement = sorted(alternatives, key=lambda d: (d["spice_level"], -d["rating"], d["price"]))[0]
        add = self._call("add_to_cart", dish_id=replacement["id"], quantity=target["quantity"])
        if not add.get("ok"):
            self._call("add_to_cart", dish_id=target["dish_id"], quantity=target["quantity"])
            return Turn(
                reply=f"I couldn't swap that in: {add['error']['message']}",
                traces=self.traces, cart=self._cart(), mode=self.mode,
            )

        return self._preview_and_ask(
            parsed,
            added_name=f"{replacement['name']} (replacing {target['name']})",
            extra_note=(
                f"\n_Swapped {target['name']} for {replacement['name']} — "
                f"spice level {replacement['spice_level']} instead of {target['spice_level']}._"
            ),
        )
