"""Pydantic request/response models (validation at the API boundary)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.services.eta import SUPPORTED_CITIES
from app.services.safety import ALLERGEN_SYNONYMS

DietLiteral = Literal["veg", "nonveg", "jain", "eggetarian"]


def _normalise_allergens(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for v in values or []:
        key = v.strip().lower().replace("-", "_")
        mapped = ALLERGEN_SYNONYMS.get(key) or ALLERGEN_SYNONYMS.get(key.replace("_", " "))
        if not mapped:
            raise ValueError(
                f"Unknown allergen '{v}'. Supported: {', '.join(sorted(set(ALLERGEN_SYNONYMS.values())))}"
            )
        if mapped not in out:
            out.append(mapped)
    return out


def _normalise_city(value: str) -> str:
    for city in SUPPORTED_CITIES:
        if city.lower() == value.strip().lower():
            return city
    raise ValueError(f"Unsupported city '{value}'. Supported: {', '.join(SUPPORTED_CITIES)}")


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=160)
    diet: DietLiteral = "veg"
    allergens: list[str] = Field(default_factory=list)
    default_budget: float = Field(default=500, ge=50, le=100000)
    city: str = "Bengaluru"

    _city = field_validator("city")(_normalise_city)
    _allergens = field_validator("allergens")(_normalise_allergens)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: "UserOut"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    diet: str
    allergens: list[str]
    default_budget: float
    city: str
    is_eval_user: bool = False


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=160)
    phone: str | None = Field(default=None, max_length=32)
    diet: DietLiteral | None = None
    allergens: list[str] | None = None
    default_budget: float | None = Field(default=None, ge=50, le=100000)
    city: str | None = None

    @field_validator("allergens")
    @classmethod
    def _allergens(cls, v):
        return None if v is None else _normalise_allergens(v)

    @field_validator("city")
    @classmethod
    def _city(cls, v):
        return None if v is None else _normalise_city(v)


class AddressIn(BaseModel):
    label: str = Field(default="Home", max_length=64)
    line1: str = Field(min_length=3, max_length=255)
    line2: str | None = Field(default=None, max_length=255)
    city: str
    pincode: str | None = Field(default=None, max_length=12)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    is_default: bool = False

    _city = field_validator("city")(_normalise_city)


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    line1: str
    line2: str | None
    city: str
    pincode: str | None
    lat: float
    lng: float
    is_default: bool


# --------------------------------------------------------------------------- #
# Eval token
# --------------------------------------------------------------------------- #
class EvalTokenRequest(BaseModel):
    diet: DietLiteral = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: float = Field(default=500, gt=0, le=1000000)

    _city = field_validator("city")(_normalise_city)
    _allergens = field_validator("allergens")(_normalise_allergens)


class EvalTokenResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: int
    profile: dict[str, Any]


# --------------------------------------------------------------------------- #
# Cart
# --------------------------------------------------------------------------- #
class CartAddRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)


class CartUpdateRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


# --------------------------------------------------------------------------- #
# Orders
# --------------------------------------------------------------------------- #
class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=8, max_length=128)
    approve_over_threshold: bool = False
    allow_over_budget: bool = False


class CancelOrderRequest(BaseModel):
    reason: str = Field(default="", max_length=255)


# --------------------------------------------------------------------------- #
# Agent / chat
# --------------------------------------------------------------------------- #
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None
    stream: bool = True


class ChatToolTrace(BaseModel):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result_summary: str = ""
    ok: bool = True


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_calls: list[ChatToolTrace] = Field(default_factory=list)
    cart: dict[str, Any] | None = None
    confirmation: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    needs_clarification: bool = False
    mode: str = "offline"


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    tool_name: str | None = None
    created_at: Any


class ChatSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    created_at: Any
    updated_at: Any


TokenResponse.model_rebuild()
