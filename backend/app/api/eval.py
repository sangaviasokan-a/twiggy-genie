"""Evaluation endpoints: the mandatory /api/eval/token plus fixtures.

``POST /api/eval/token`` mints a *fresh, isolated* user for every valid request
and returns a bearer token that works against both the REST API and the MCP
server at /mcp.
"""
from __future__ import annotations

import secrets

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.models import Address, DatasetIntent, User
from app.schemas.models import EvalTokenRequest, EvalTokenResponse
from app.services.eta import SUPPORTED_CITIES, city_centroid
from app.services.safety import KNOWN_ALLERGENS

router = APIRouter(prefix="/eval", tags=["evaluation"])


@router.post("/token", response_model=EvalTokenResponse)
def issue_eval_token(payload: EvalTokenRequest, db: DbSession) -> EvalTokenResponse:
    """Create an isolated throwaway user and return a bearer token for it."""
    unique = secrets.token_hex(8)
    user = User(
        email=f"eval+{unique}@eval.twiggy.local",
        hashed_password=hash_password(secrets.token_urlsafe(32)),
        full_name=f"Eval User {unique[:6]}",
        diet=payload.diet,
        allergens=list(payload.allergens),
        default_budget=float(payload.budget),
        city=payload.city,
        is_eval_user=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    lat, lng = city_centroid(payload.city)
    db.add(Address(
        user_id=user.id, label="Eval address", line1=f"Eval address, {payload.city}",
        city=payload.city, lat=lat, lng=lng, is_default=True,
    ))
    db.commit()

    token = create_access_token(
        user.id, extra_claims={"email": user.email, "scope": "eval"}
    )
    return EvalTokenResponse(
        token=token,
        expires_in=settings.access_token_expire_minutes * 60,
        user_id=user.id,
        profile={
            "diet": user.diet,
            "allergens": list(user.allergens or []),
            "city": user.city,
            "budget": user.default_budget,
            "is_eval_user": True,
        },
    )


@router.get("/intents")
def list_intents(
    user: CurrentUser,
    db: DbSession,
    limit: int = Query(default=40, ge=1, le=40),
) -> dict:
    """The official sample intents imported from the dataset."""
    intents = db.scalars(
        select(DatasetIntent).order_by(DatasetIntent.id).limit(limit)
    ).all()
    return {
        "count": len(intents),
        "source": "dataset/intents.json (official)",
        "intents": [
            {"id": i.id, "text": i.text, "profile": i.profile, "expect": i.expect}
            for i in intents
        ],
    }


@router.get("/metadata")
def eval_metadata() -> dict:
    """Static facts the eval harness and hidden tests may need."""
    return {
        "supported_cities": SUPPORTED_CITIES,
        "known_allergens": KNOWN_ALLERGENS,
        "diet_options": ["veg", "nonveg", "jain", "eggetarian"],
        "high_value_approval_threshold": settings.high_value_approval_threshold,
        "confirmation_ttl_seconds": settings.confirmation_ttl_seconds,
        "taxes_rate": settings.taxes_rate,
        "delivery_fee": settings.delivery_fee,
        "free_delivery_threshold": settings.free_delivery_threshold,
        "mcp_endpoint": settings.mcp_path,
        "mcp_public_url": settings.mcp_public_url,
        "tool_names": [
            "search_restaurants", "get_menu", "add_to_cart", "view_cart",
            "preview_order", "place_order", "track_order", "cancel_order",
        ],
        "order_lifecycle": [
            "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED",
        ],
    }


@router.get("/health")
def eval_health(db: DbSession) -> dict:
    """Readiness probe used by the eval script and deployment checks."""
    from sqlalchemy import func

    from app.db.models import Dish, Restaurant

    restaurants = db.scalar(select(func.count()).select_from(Restaurant)) or 0
    dishes = db.scalar(select(func.count()).select_from(Dish)) or 0
    intents = db.scalar(select(func.count()).select_from(DatasetIntent)) or 0
    ready = restaurants > 0 and dishes > 0
    if not ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "dataset_not_seeded", "message": "Run the dataset importer first."},
        )
    return {
        "status": "ok",
        "restaurants": restaurants,
        "dishes": dishes,
        "intents": intents,
        "mcp_endpoint": settings.mcp_path,
        "agent_mode": "llm" if settings.llm_enabled else "offline",
    }
