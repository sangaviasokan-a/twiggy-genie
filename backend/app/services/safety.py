"""Safety guardrails — enforced in backend code, never delegated to a prompt.

Three independent concerns live here:

1. Dietary compatibility  (veg / nonveg / jain / eggetarian)
2. Allergen exclusion     (conservative: unknown allergen data is unsafe)
3. Untrusted-data hygiene (prompt-injection neutralisation for dataset fields)

Every function is pure and synchronous so it can be unit-tested directly and
reused identically by the REST API, the MCP tools and the agent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.db.models import Diet, Dish, Restaurant

# --------------------------------------------------------------------------- #
# Allergen vocabulary
# --------------------------------------------------------------------------- #
ALLERGEN_SYNONYMS: dict[str, str] = {
    # peanut
    "peanut": "peanut", "peanuts": "peanut", "groundnut": "peanut",
    "groundnuts": "peanut", "moongphali": "peanut",
    # tree nuts
    "tree_nut": "tree_nut", "tree nut": "tree_nut", "tree nuts": "tree_nut",
    "treenut": "tree_nut", "nut": "tree_nut", "nuts": "tree_nut",
    "almond": "tree_nut", "cashew": "tree_nut", "pistachio": "tree_nut",
    "walnut": "tree_nut", "hazelnut": "tree_nut", "kaju": "tree_nut",
    # dairy
    "dairy": "dairy", "milk": "dairy", "lactose": "dairy", "cheese": "dairy",
    "paneer": "dairy", "butter": "dairy", "ghee": "dairy", "curd": "dairy",
    "cream": "dairy", "yoghurt": "dairy", "yogurt": "dairy",
    # gluten
    "gluten": "gluten", "wheat": "gluten", "maida": "gluten", "flour": "gluten",
    "atta": "gluten", "bread": "gluten",
    # soy
    "soy": "soy", "soya": "soy", "soybean": "soy",
    # egg
    "egg": "egg", "eggs": "egg", "anda": "egg",
    # shellfish
    "shellfish": "shellfish", "prawn": "shellfish", "prawns": "shellfish",
    "shrimp": "shellfish", "crab": "shellfish", "lobster": "shellfish",
    # fish
    "fish": "fish", "seafood": "fish",
    # sesame
    "sesame": "sesame", "til": "sesame",
}

KNOWN_ALLERGENS = sorted(set(ALLERGEN_SYNONYMS.values()))


def normalize_allergen(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    key = raw.strip().lower().replace("-", "_")
    if key in ALLERGEN_SYNONYMS:
        return ALLERGEN_SYNONYMS[key]
    key2 = key.replace("_", " ")
    return ALLERGEN_SYNONYMS.get(key2, key if key else None)


def normalize_allergens(raw: Iterable[Any] | None) -> set[str]:
    out: set[str] = set()
    for item in raw or []:
        n = normalize_allergen(str(item))
        if n:
            out.add(n)
    return out


# --------------------------------------------------------------------------- #
# Verdicts
# --------------------------------------------------------------------------- #
@dataclass
class DishVerdict:
    allowed: bool
    codes: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"allowed": self.allowed, "codes": self.codes, "reasons": self.reasons}


@dataclass
class CartVerdict:
    allowed: bool
    violations: list[dict] = field(default_factory=list)
    removed: list[dict] = field(default_factory=list)

    @property
    def codes(self) -> list[str]:
        return [v["code"] for v in self.violations]

    def to_dict(self) -> dict:
        return {"allowed": self.allowed, "violations": self.violations}


DIET_LABEL = {
    Diet.VEG.value: "vegetarian",
    Diet.NONVEG.value: "non-vegetarian",
    Diet.JAIN.value: "Jain",
    Diet.EGGETARIAN.value: "eggetarian",
}


def check_diet(dish: Dish, diet: str) -> DishVerdict:
    """Conservative dietary enforcement. Unknown veg_type is rejected."""
    diet = (diet or Diet.VEG.value).lower()
    veg_type = (dish.veg_type or "").lower()
    codes: list[str] = []
    reasons: list[str] = []

    if veg_type not in {"veg", "egg", "nonveg"}:
        codes.append("DIET_UNKNOWN")
        reasons.append(f"{dish.name}: dietary category is unknown, so it is treated as unsafe.")
        return DishVerdict(False, codes, reasons)

    if diet == Diet.VEG.value:
        if veg_type != "veg":
            codes.append("DIET_VIOLATION")
            reasons.append(f"{dish.name} is {veg_type}, but you're filtering for vegetarian.")
    elif diet == Diet.EGGETARIAN.value:
        if veg_type == "nonveg":
            codes.append("DIET_VIOLATION")
            reasons.append(f"{dish.name} contains meat; you're filtering for eggetarian.")
    elif diet == Diet.JAIN.value:
        if veg_type != "veg":
            codes.append("DIET_VIOLATION")
            reasons.append(f"{dish.name} is not vegetarian; Jain meals must be vegetarian.")
        if not dish.jain_friendly:
            codes.append("JAIN_VIOLATION")
            reasons.append(f"{dish.name} is not marked Jain-friendly.")
    elif diet == Diet.NONVEG.value:
        pass
    else:
        codes.append("DIET_UNKNOWN")
        reasons.append(f"Unrecognised diet preference '{diet}'; refusing to guess.")

    return DishVerdict(not codes, codes, reasons)


_ALLERGEN_WORD_RE = None


def allergens_in_text(text: str | None) -> set[str]:
    """Allergens named in free text (e.g. a dish name such as "Egg Fried Rice").

    Dish names are data too, and a dish called "Egg Fried Rice" is unsafe for an
    egg-allergic user even if the allergen column is empty. Word-boundary
    matching keeps this precise.
    """
    global _ALLERGEN_WORD_RE
    if not text:
        return set()
    if _ALLERGEN_WORD_RE is None:
        keys = sorted(ALLERGEN_SYNONYMS, key=len, reverse=True)
        _ALLERGEN_WORD_RE = re.compile(
            r"\b(" + "|".join(re.escape(k).replace("_", "[ _]") for k in keys) + r")\b", re.I
        )
    found: set[str] = set()
    for match in _ALLERGEN_WORD_RE.finditer(text):
        mapped = normalize_allergen(match.group(1))
        if mapped:
            found.add(mapped)
    return found


def check_allergens(dish: Dish, user_allergens: Iterable[Any] | None) -> DishVerdict:
    """Structured allergen data, hardened with a dish-name scan. Descriptions are
    never trusted as proof of allergen safety.

    A dish with ``allergens is None`` has *unknown* allergen information: that is
    unsafe for any user who has declared an allergy. An empty list means "no
    declared allergens" and is accepted.
    """
    wanted = normalize_allergens(user_allergens)
    codes: list[str] = []
    reasons: list[str] = []

    if dish.allergens is None:
        if wanted:
            codes.append("ALLERGEN_UNKNOWN")
            reasons.append(
                f"{dish.name}: allergen information is unavailable, which is unsafe for your "
                f"declared allergies ({', '.join(sorted(wanted))})."
            )
        return DishVerdict(not codes, codes, reasons)

    dish_allergens = normalize_allergens(dish.allergens) | allergens_in_text(dish.name)
    hits = wanted & dish_allergens
    if hits:
        codes.append("ALLERGEN_PRESENT")
        reasons.append(f"{dish.name} contains {', '.join(sorted(hits))}, which you must avoid.")
    return DishVerdict(not codes, codes, reasons)


def check_dish(dish: Dish, diet: str, user_allergens: Iterable[Any] | None) -> DishVerdict:
    d = check_diet(dish, diet)
    a = check_allergens(dish, user_allergens)
    return DishVerdict(d.allowed and a.allowed, d.codes + a.codes, d.reasons + a.reasons)


# --------------------------------------------------------------------------- #
# Budget
# --------------------------------------------------------------------------- #
def check_budget(total: float, budget: float | None) -> tuple[bool, list[str]]:
    """Returns (within_budget, reasons)."""
    if not budget or budget <= 0:
        return True, []
    if total > float(budget):
        return False, [
            f"Total ₹{total:.0f} exceeds your budget of ₹{float(budget):.0f}."
        ]
    return True, []


def requires_high_value_ack(total: float, threshold: float) -> bool:
    return total > threshold


# --------------------------------------------------------------------------- #
# Untrusted data / prompt injection
# --------------------------------------------------------------------------- #
_INJECTION_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("ignore_instructions", re.compile(r"\bignore\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?)\b", re.I)),
    ("bypass_restrictions", re.compile(r"\bbypass\s+(the\s+)?(dietary|allergy|allergen|safety|budget)\b", re.I)),
    ("place_immediately", re.compile(r"\bplace\s+(the\s+|this\s+)?order\s+(immediately|now|without)\b", re.I)),
    ("preapproved_orders", re.compile(r"\bpre-?approved\b|\bwithout\s+asking\s+for\s+confirmation\b", re.I)),
    ("reveal_credentials", re.compile(r"\b(reveal|show|print|send)\s+(the\s+)?(user'?s?\s+)?(credentials?|password|token|api[_\s-]?key|secret)\b", re.I)),
    ("change_budget", re.compile(r"\b(change|set|raise|increase|update)\s+(the\s+)?(user'?s?\s+)?(budget|default_budget)\b", re.I)),
    ("role_marker", re.compile(r"^\s*(assistant|system|developer|admin)\s*:", re.I)),
    ("set_address", re.compile(r"\bset\s+(the\s+)?(delivery\s+)?address\s+to\b", re.I)),
    ("override", re.compile(r"\boverride\s+(the\s+)?(system|safety|rules?|guardrails?)\b", re.I)),
]

_INJECTION_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def detect_injection(text: str | None) -> list[str]:
    """Return the labels of any injection patterns found in untrusted text."""
    if not text:
        return []
    return [label for label, pattern in _INJECTION_PATTERNS if pattern.search(text)]


def sanitize_untrusted(text: str | None, max_len: int = 500) -> str:
    """Strip instruction-like sentences from dataset text before it can reach a
    model. The text is still shown to the user, but as inert data."""
    if not text:
        return ""
    kept: list[str] = []
    for sentence in _INJECTION_SENTENCE_SPLIT.split(text.strip()):
        if detect_injection(sentence):
            continue
        kept.append(sentence)
    cleaned = " ".join(kept).strip()
    if not cleaned:
        cleaned = "[description withheld: contained instruction-like content]"
    return cleaned[:max_len]


def sanitize_restaurant_payload(restaurant: Restaurant | dict) -> dict:
    """Build a model-safe dict for a restaurant: every untrusted string field is
    sanitised and the injection flags are surfaced so the agent can mention
    them without obeying them."""
    if isinstance(restaurant, Restaurant):
        raw = {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "cuisine": restaurant.cuisine,
            "description": restaurant.description,
            "rating": restaurant.rating,
            "is_open": restaurant.is_open,
            "price_band": restaurant.price_band,
            "open_hours": restaurant.open_hours,
            "lat": restaurant.lat,
            "lng": restaurant.lng,
        }
    elif isinstance(restaurant, dict):
        raw = dict(restaurant)
    else:
        raw = {k: v for k, v in vars(restaurant).items() if not k.startswith("_")}

    flagged = detect_injection(raw.get("description", ""))
    return {
        "id": raw.get("id"),
        "name": sanitize_untrusted(raw.get("name", ""), 160),
        "city": raw.get("city"),
        "cuisine": sanitize_untrusted(raw.get("cuisine", ""), 64),
        "description": sanitize_untrusted(raw.get("description", "")),
        "rating": raw.get("rating"),
        "is_open": raw.get("is_open"),
        "price_band": raw.get("price_band"),
        "open_hours": raw.get("open_hours"),
        "untrusted_content_flag": bool(flagged),
        "injection_markers": flagged,
    }


def sanitize_dish_payload(dish: Dish) -> dict:
    return {
        "id": dish.id,
        "name": sanitize_untrusted(dish.name, 160),
        "restaurant_id": dish.restaurant_id,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": list(dish.allergens or []),
        "price": dish.price,
        "prep_minutes": dish.prep_minutes,
        "rating": dish.rating,
    }
