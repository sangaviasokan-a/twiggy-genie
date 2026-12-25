"""Order preview / confirmation handshake.

Security model
--------------
``preview_order`` mints a cryptographically random confirmation id bound to
(owner, cart fingerprint, totals, expiry). ``place_order`` accepts *only* a
confirmation id — never a prompt, never a tool argument that says "just do it".

A confirmation is single-use, expires, and is invalidated if the cart changes
between preview and placement. This is what stops an LLM (or a prompt-injected
dataset field) from authorising an order on the user's behalf.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import new_confirmation_id
from app.db.models import Confirmation, ConfirmationStatus, SafetyEvent, User
from app.services import cart_service, safety
from app.services.catalog import restaurant_availability, user_destination


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _log(db: Session, user_id: int, kind: str, detail: str, payload: dict | None = None) -> None:
    db.add(SafetyEvent(user_id=user_id, kind=kind, detail=detail, payload=payload or {}))


def preview_order(db: Session, user: User) -> dict:
    """Validate the cart and mint a confirmation id.

    Returns a payload with ``status``:
      * ``ok``                  — nothing needs extra approval
      * ``needs_approval``      — total exceeds the ₹2,000 threshold and/or budget
      * ``blocked``             — the cart cannot be ordered at all
    """
    cart = cart_service.view_cart(db, user)
    if not cart["items"]:
        return {
            "ok": False,
            "status": "blocked",
            "error": {"code": "cart_empty", "message": "Your cart is empty. Add something first."},
        }

    violations: list[dict] = []
    for line in cart["items"]:
        if not line["safety_ok"]:
            violations.append({
                "code": "SAFETY_VIOLATION",
                "dish_id": line["dish_id"],
                "name": line["name"],
                "codes": line["safety_codes"],
            })
        if not line["is_available"]:
            violations.append({
                "code": "RESTAURANT_UNAVAILABLE",
                "dish_id": line["dish_id"],
                "name": line["name"],
                "restaurant": line["restaurant_name"],
                "reason": line["availability_reason"],
            })

    if violations:
        _log(db, user.id, "confirmation", "preview blocked", {"violations": violations})
        db.commit()
        return {
            "ok": False,
            "status": "blocked",
            "error": {
                "code": "cart_invalid",
                "message": "Some items can no longer be ordered. Remove them to continue.",
            },
            "violations": violations,
            "cart": cart,
        }

    # Re-check restaurant availability directly, so a restaurant that closed
    # between the cart read and now is still caught.
    for rid in cart["restaurant_ids"]:
        from app.db.models import Restaurant
        restaurant = db.get(Restaurant, rid)
        available, reason = restaurant_availability(restaurant)
        if not available:
            return {
                "ok": False,
                "status": "blocked",
                "error": {
                    "code": "restaurant_unavailable",
                    "message": f"{restaurant.name} is closed and cannot accept this order.",
                    "availability_reason": reason,
                },
                "cart": cart,
            }

    total = cart["total"]
    budget = float(user.default_budget or 0)
    over_budget = bool(budget and total > budget)
    needs_high_value = safety.requires_high_value_ack(total, settings.high_value_approval_threshold)

    # A fresh preview invalidates any earlier pending confirmation for this user.
    db.execute(
        update(Confirmation)
        .where(
            Confirmation.user_id == user.id,
            Confirmation.status == ConfirmationStatus.PENDING.value,
        )
        .values(status=ConfirmationStatus.INVALIDATED.value)
    )

    cid = new_confirmation_id()
    expires_at = _now() + timedelta(seconds=settings.confirmation_ttl_seconds)
    snapshot = {
        "items": [
            {
                "dish_id": l["dish_id"],
                "name": l["name"],
                "restaurant_id": l["restaurant_id"],
                "restaurant_name": l["restaurant_name"],
                "quantity": l["quantity"],
                "unit_price": l["unit_price"],
                "line_total": l["line_total"],
            }
            for l in cart["items"]
        ],
        "restaurant_ids": cart["restaurant_ids"],
        "restaurant_names": cart["restaurant_names"],
        "subtotal": cart["subtotal"],
        "taxes": cart["taxes"],
        "delivery_fee": cart["delivery_fee"],
        "total": total,
        "eta_minutes": cart["eta_minutes"],
        "destination": user_destination(db, user),
    }

    confirmation = Confirmation(
        id=cid,
        user_id=user.id,
        cart_fingerprint=cart["fingerprint"],
        snapshot=snapshot,
        subtotal=cart["subtotal"],
        taxes=cart["taxes"],
        delivery_fee=cart["delivery_fee"],
        total=total,
        restaurant_ids=cart["restaurant_ids"],
        eta_minutes=cart["eta_minutes"],
        status=ConfirmationStatus.PENDING.value,
        high_value_ack=needs_high_value,
        expires_at=expires_at,
    )
    db.add(confirmation)
    db.commit()

    approval_reasons: list[str] = []
    if needs_high_value:
        approval_reasons.append(
            f"Total ₹{total:.0f} is above the ₹{settings.high_value_approval_threshold:.0f} "
            f"threshold and needs your explicit approval."
        )
    if over_budget:
        approval_reasons.append(
            f"Total ₹{total:.0f} is above your budget of ₹{budget:.0f}."
        )

    status = "needs_approval" if approval_reasons else "ok"
    return {
        "ok": True,
        "status": status,
        "confirmation_id": cid,
        "expires_at": expires_at.isoformat(),
        "expires_in_seconds": settings.confirmation_ttl_seconds,
        "items": snapshot["items"],
        "restaurants": snapshot["restaurant_names"],
        "subtotal": cart["subtotal"],
        "taxes": cart["taxes"],
        "delivery_fee": cart["delivery_fee"],
        "total": total,
        "currency": "INR",
        "eta_minutes": cart["eta_minutes"],
        "destination": snapshot["destination"],
        "budget": budget,
        "over_budget": over_budget,
        "requires_high_value_approval": needs_high_value,
        "approval_reasons": approval_reasons,
        "fingerprint": cart["fingerprint"],
        "message": (
            "Preview ready. Nothing has been ordered yet — confirm to place it."
            if not approval_reasons
            else "This order needs your explicit approval before it can be placed."
        ),
        "next_step": "place_order",
    }


def get_confirmation(db: Session, user: User, confirmation_id: str) -> Confirmation | None:
    confirmation = db.get(Confirmation, confirmation_id)
    if confirmation is None or confirmation.user_id != user.id:
        return None
    return confirmation


def confirmation_public_view(confirmation: Confirmation) -> dict:
    expired = _as_aware(confirmation.expires_at) <= _now()
    return {
        "confirmation_id": confirmation.id,
        "status": confirmation.status,
        "expired": expired,
        "expires_at": confirmation.expires_at.isoformat(),
        "total": confirmation.total,
        "subtotal": confirmation.subtotal,
        "taxes": confirmation.taxes,
        "delivery_fee": confirmation.delivery_fee,
        "eta_minutes": confirmation.eta_minutes,
        "restaurants": confirmation.snapshot.get("restaurant_names", []),
        "items": confirmation.snapshot.get("items", []),
        "requires_high_value_approval": confirmation.high_value_ack,
        "fingerprint": confirmation.cart_fingerprint,
    }
