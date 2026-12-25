"""Authentication and user profile routes."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.core.security import create_access_token, hash_password, verify_password
from app.db.models import Address, User
from app.schemas.models import (
    AddressIn,
    AddressOut,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
    UserUpdate,
)
from app.services.eta import city_centroid

router = APIRouter(tags=["auth"])


def _issue_token(user: User) -> TokenResponse:
    token = create_access_token(user.id, extra_claims={"email": user.email})
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserOut.model_validate(user),
    )


@router.post("/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: DbSession) -> TokenResponse:
    existing = db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "email_taken", "message": "An account with that email already exists."},
        )
    user = User(
        email=payload.email.lower(),
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        diet=payload.diet,
        allergens=list(payload.allergens),
        default_budget=payload.default_budget,
        city=payload.city,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Give every new user a default address at their city centre so delivery
    # ETAs work before they configure anything.
    lat, lng = city_centroid(user.city)
    db.add(Address(
        user_id=user.id, label="Home", line1=f"City centre, {user.city}",
        city=user.city, lat=lat, lng=lng, is_default=True,
    ))
    db.commit()
    db.refresh(user)
    return _issue_token(user)


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: DbSession) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "Incorrect email or password."},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "account_disabled", "message": "This account is disabled."},
        )
    return _issue_token(user)


@router.post("/auth/logout")
def logout(user: CurrentUser) -> dict:
    """Tokens are stateless JWTs: logout is a client-side discard. The endpoint
    exists so clients have a single, explicit call to make."""
    return {"ok": True, "message": "Signed out. Discard the bearer token on the client."}


@router.get("/auth/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #
@router.patch("/users/me", response_model=UserOut)
def update_profile(payload: UserUpdate, user: CurrentUser, db: DbSession) -> UserOut:
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    for key, value in data.items():
        setattr(user, key, value)
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


# --------------------------------------------------------------------------- #
# Addresses
# --------------------------------------------------------------------------- #
@router.get("/users/me/addresses", response_model=list[AddressOut])
def list_addresses(user: CurrentUser, db: DbSession) -> list[AddressOut]:
    return [AddressOut.model_validate(a) for a in user.addresses]


@router.post("/users/me/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
def create_address(payload: AddressIn, user: CurrentUser, db: DbSession) -> AddressOut:
    if payload.is_default:
        for a in user.addresses:
            a.is_default = False
    address = Address(user_id=user.id, **payload.model_dump())
    if not user.addresses:
        address.is_default = True
    db.add(address)
    db.commit()
    db.refresh(address)
    return AddressOut.model_validate(address)


@router.patch("/users/me/addresses/{address_id}", response_model=AddressOut)
def update_address(
    address_id: int, payload: AddressIn, user: CurrentUser, db: DbSession
) -> AddressOut:
    address = db.get(Address, address_id)
    if address is None or address.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "address_not_found", "message": "No such address for this user."},
        )
    if payload.is_default:
        for a in user.addresses:
            a.is_default = False
    for key, value in payload.model_dump().items():
        setattr(address, key, value)
    db.commit()
    db.refresh(address)
    return AddressOut.model_validate(address)


@router.delete("/users/me/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_address(address_id: int, user: CurrentUser, db: DbSession) -> None:
    address = db.get(Address, address_id)
    if address is None or address.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "address_not_found", "message": "No such address for this user."},
        )
    was_default = address.is_default
    db.delete(address)
    db.commit()
    if was_default:
        remaining = [a for a in user.addresses]
        if remaining:
            remaining[0].is_default = True
            db.commit()
