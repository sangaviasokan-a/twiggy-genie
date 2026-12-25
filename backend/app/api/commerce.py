"""Commerce routes: discovery, menus, dish search, cart and order preview."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession
from app.db.models import User
from app.schemas.models import CartAddRequest, CartUpdateRequest
from app.services import cart_service, catalog, confirmation, safety, tools
from app.services.eta import SUPPORTED_CITIES

router = APIRouter(tags=["commerce"])

DietQuery = Query(default=None, pattern="^(veg|nonveg|jain|eggetarian)$")


def _allergen_list(raw: str | None, user: User) -> list[str] | None:
    if raw is None:
        return None
    return [a for a in (x.strip() for x in raw.split(",")) if a]


# --------------------------------------------------------------------------- #
# Discovery
# --------------------------------------------------------------------------- #
@router.get("/restaurants")
def list_restaurants(
    user: CurrentUser,
    db: DbSession,
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    q: str | None = Query(default=None, description="Free-text match on name, cuisine or description"),
    diet: str | None = DietQuery,
    jain_only: bool = Query(default=False),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_price_band: int | None = Query(default=None, ge=1, le=4),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    exclude_allergens: str | None = Query(default=None, description="Comma separated"),
    open_only: bool = Query(default=True),
    limit: int = Query(default=20, ge=1, le=50),
) -> dict:
    return catalog.search_restaurants(
        db, user,
        city=city, cuisine=cuisine, query=q, diet=diet, jain_only=jain_only,
        min_rating=min_rating, max_price_band=max_price_band,
        max_eta_minutes=max_eta_minutes,
        exclude_allergens=_allergen_list(exclude_allergens, user),
        open_only=open_only, limit=limit,
    )


@router.get("/restaurants/{restaurant_id}")
def restaurant_detail(restaurant_id: str, user: CurrentUser, db: DbSession) -> dict:
    from app.db.models import Restaurant
    from app.services.catalog import restaurant_availability, user_destination, _restaurant_eta

    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "restaurant_not_found", "message": f"No restaurant '{restaurant_id}'."},
        )
    available, reason = restaurant_availability(restaurant)
    dest = user_destination(db, user)
    payload = safety.sanitize_restaurant_payload(restaurant)
    payload.update({
        "is_available": available,
        "availability_reason": reason,
        "eta_minutes": _restaurant_eta(restaurant, dest)["eta_minutes"],
        "dish_count": len(restaurant.dishes),
    })
    return payload


@router.get("/restaurants/{restaurant_id}/menu")
def menu(
    restaurant_id: str,
    user: CurrentUser,
    db: DbSession,
    include_incompatible: bool = Query(default=True),
) -> dict:
    result = catalog.get_menu(db, user, restaurant_id, include_incompatible=include_incompatible)
    if "error" in result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "restaurant_not_found", "message": f"No restaurant '{restaurant_id}'."},
        )
    return result


@router.get("/dishes")
def list_dishes(
    user: CurrentUser,
    db: DbSession,
    q: str | None = Query(default=None),
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    restaurant_id: str | None = Query(default=None),
    diet: str | None = DietQuery,
    jain_only: bool = Query(default=False),
    min_price: float | None = Query(default=None, ge=0),
    max_price: float | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    spice_level: int | None = Query(default=None, ge=0, le=5),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    exclude_allergens: str | None = Query(default=None),
    open_only: bool = Query(default=True),
    limit: int = Query(default=25, ge=1, le=50),
) -> dict:
    return catalog.search_dishes(
        db, user,
        query=q, city=city, cuisine=cuisine, restaurant_id=restaurant_id,
        diet=diet, jain_only=jain_only, min_price=min_price, max_price=max_price,
        min_rating=min_rating, spice_level=spice_level, min_spice=min_spice,
        max_spice=max_spice, max_eta_minutes=max_eta_minutes,
        exclude_allergens=_allergen_list(exclude_allergens, user),
        open_only=open_only, limit=limit,
    )


@router.get("/catalog/facets")
def facets(db: DbSession, user: CurrentUser) -> dict:
    return {
        "cities": SUPPORTED_CITIES,
        "cuisines": catalog.list_cuisines(db),
        "diets": ["veg", "nonveg", "jain", "eggetarian"],
        "allergens": safety.KNOWN_ALLERGENS,
    }


# --------------------------------------------------------------------------- #
# Cart
# --------------------------------------------------------------------------- #
@router.get("/cart")
def get_cart(user: CurrentUser, db: DbSession) -> dict:
    return cart_service.view_cart(db, user)


@router.post("/cart/items", status_code=status.HTTP_201_CREATED)
def add_cart_item(payload: CartAddRequest, user: CurrentUser, db: DbSession) -> dict:
    result = cart_service.add_item(db, user, payload.dish_id, payload.quantity)
    if not result["ok"]:
        code = result["error"]["code"]
        http_status = {
            "dish_not_found": status.HTTP_404_NOT_FOUND,
            "restaurant_unavailable": status.HTTP_409_CONFLICT,
            "dietary_violation": 422,
            "allergen_violation": 422,
            "invalid_quantity": status.HTTP_400_BAD_REQUEST,
        }.get(code, status.HTTP_400_BAD_REQUEST)
        raise HTTPException(status_code=http_status, detail=result["error"])
    return result


@router.patch("/cart/items/{dish_id}")
def update_cart_item(
    dish_id: str, payload: CartUpdateRequest, user: CurrentUser, db: DbSession
) -> dict:
    result = cart_service.set_quantity(db, user, dish_id, payload.quantity)
    if not result["ok"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=result["error"]
        )
    return result


@router.delete("/cart/items/{dish_id}")
def delete_cart_item(dish_id: str, user: CurrentUser, db: DbSession) -> dict:
    result = cart_service.remove_item(db, user, dish_id)
    if not result["ok"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=result["error"])
    return result


@router.delete("/cart")
def empty_cart(user: CurrentUser, db: DbSession) -> dict:
    return cart_service.clear_cart(db, user)


# --------------------------------------------------------------------------- #
# Preview
# --------------------------------------------------------------------------- #
@router.post("/orders/preview")
def preview(user: CurrentUser, db: DbSession) -> dict:
    result = confirmation.preview_order(db, user)
    if not result.get("ok") and result.get("error", {}).get("code") == "cart_empty":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["error"])
    return result


@router.get("/orders/preview/{confirmation_id}")
def get_preview(confirmation_id: str, user: CurrentUser, db: DbSession) -> dict:
    found = confirmation.get_confirmation(db, user, confirmation_id)
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "confirmation_not_found", "message": "No such confirmation for this user."},
        )
    return {"ok": True, **confirmation.confirmation_public_view(found)}
