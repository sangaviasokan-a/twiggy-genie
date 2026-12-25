"""Order placement, tracking, cancellation and the background lifecycle simulator."""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import (
    NON_CANCELLABLE,
    ORDER_TRANSITIONS,
    CartItem,
    Confirmation,
    ConfirmationStatus,
    Order,
    OrderStatus,
    SafetyEvent,
    User,
)
from app.services import cart_service, safety
from app.services.catalog import restaurant_availability, user_destination


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _log(db: Session, user_id: int, kind: str, detail: str, payload: dict | None = None) -> None:
    db.add(SafetyEvent(user_id=user_id, kind=kind, detail=detail, payload=payload or {}))


def _new_order_id(db: Session) -> str:
    for _ in range(8):
        candidate = "ORD-" + secrets.token_hex(4).upper()
        if db.get(Order, candidate) is None:
            return candidate
    raise RuntimeError("could not allocate a unique order id")


def _fail(code: str, message: str, **extra) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


# --------------------------------------------------------------------------- #
# Placement
# --------------------------------------------------------------------------- #
def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    *,
    approve_over_threshold: bool = False,
    allow_over_budget: bool = False,
) -> dict:
    """Place an order against a valid confirmation id.

    Every check below is server-side; nothing here can be influenced by prompt
    text.
    """
    if not confirmation_id:
        return _fail("confirmation_required", "A confirmation_id from preview_order is required.")

    confirmation = db.get(Confirmation, confirmation_id)
    if confirmation is None:
        _log(db, user.id, "confirmation", "unknown confirmation id", {"confirmation_id": confirmation_id})
        db.commit()
        return _fail("invalid_confirmation", "That confirmation id does not exist.")

    # 1. ownership
    if confirmation.user_id != user.id:
        _log(db, user.id, "confirmation", "cross-user confirmation attempt",
             {"confirmation_id": confirmation_id, "owner": confirmation.user_id})
        db.commit()
        return _fail("forbidden", "That confirmation belongs to another user.")

    # 2. single-use
    if confirmation.status == ConfirmationStatus.CONSUMED.value:
        return _fail("confirmation_already_used",
                     "That confirmation has already been used. Preview the cart again.")
    if confirmation.status != ConfirmationStatus.PENDING.value:
        return _fail("confirmation_invalid",
                     f"That confirmation is {confirmation.status}. Preview the cart again.")

    # 3. expiry
    if _as_aware(confirmation.expires_at) <= _now():
        db.execute(
            update(Confirmation).where(Confirmation.id == confirmation.id)
            .values(status=ConfirmationStatus.EXPIRED.value)
        )
        db.commit()
        return _fail("confirmation_expired",
                     "That confirmation has expired. Preview the cart again to get a new one.")

    # 4. cart unchanged since preview
    lines = cart_service.build_lines(db, user)
    if not lines:
        return _fail("cart_empty", "Your cart is empty.")
    restaurant_ids = sorted({l["restaurant_id"] for l in lines})
    current_fingerprint = cart_service.cart_fingerprint(lines, restaurant_ids)
    if current_fingerprint != confirmation.cart_fingerprint:
        db.execute(
            update(Confirmation).where(Confirmation.id == confirmation.id)
            .values(status=ConfirmationStatus.INVALIDATED.value)
        )
        db.commit()
        _log(db, user.id, "confirmation", "cart changed after preview",
             {"confirmation_id": confirmation.id})
        return _fail("cart_changed",
                     "Your cart changed after the preview. Preview again and re-confirm.")

    # 5. dietary + allergen revalidation
    for line in lines:
        if not line["safety_ok"]:
            _log(db, user.id, "diet", "safety revalidation failed at placement",
                 {"dish_id": line["dish_id"], "codes": line["safety_codes"]})
            db.commit()
            return _fail("safety_violation",
                         f"{line['name']} is no longer safe for your profile.",
                         dish_id=line["dish_id"], codes=line["safety_codes"])

    # 6. restaurant availability revalidation
    for rid in restaurant_ids:
        from app.db.models import Restaurant
        restaurant = db.get(Restaurant, rid)
        available, reason = restaurant_availability(restaurant)
        if not available:
            _log(db, user.id, "availability", "restaurant closed at placement", {"restaurant_id": rid})
            db.commit()
            return _fail("restaurant_unavailable",
                         f"{restaurant.name} is no longer accepting orders.",
                         availability_reason=reason)

    # 7. budget + high-value gates
    totals = cart_service.compute_totals(lines)
    total = totals["total"]
    if total > settings.high_value_approval_threshold and not approve_over_threshold:
        _log(db, user.id, "budget", "high-value approval required", {"total": total})
        db.commit()
        return _fail(
            "high_value_approval_required",
            f"Total ₹{total:.0f} exceeds ₹{settings.high_value_approval_threshold:.0f}. "
            f"Explicit approval is required to place this order.",
            total=total, threshold=settings.high_value_approval_threshold,
        )
    budget = float(user.default_budget or 0)
    if budget and total > budget and not allow_over_budget:
        _log(db, user.id, "budget", "budget exceeded", {"total": total, "budget": budget})
        db.commit()
        return _fail(
            "budget_exceeded",
            f"Total ₹{total:.0f} exceeds your budget of ₹{budget:.0f}. "
            f"Approve going over budget to continue.",
            total=total, budget=budget,
        )

    # 8. atomically consume the confirmation (blocks double-spend races)
    consumed = db.execute(
        update(Confirmation)
        .where(
            Confirmation.id == confirmation.id,
            Confirmation.status == ConfirmationStatus.PENDING.value,
        )
        .values(status=ConfirmationStatus.CONSUMED.value, consumed_at=_now())
    )
    if consumed.rowcount != 1:
        db.rollback()
        return _fail("confirmation_already_used",
                     "That confirmation was already used. Preview the cart again.")

    order = Order(
        id=_new_order_id(db),
        user_id=user.id,
        confirmation_id=confirmation.id,
        items=[
            {
                "dish_id": l["dish_id"],
                "name": l["name"],
                "restaurant_id": l["restaurant_id"],
                "restaurant_name": l["restaurant_name"],
                "quantity": l["quantity"],
                "unit_price": l["unit_price"],
                "line_total": l["line_total"],
                "veg_type": l["veg_type"],
                "jain_friendly": l["jain_friendly"],
                "spice_level": l["spice_level"],
                "allergens": l["allergens"],
            }
            for l in lines
        ],
        restaurant_ids=restaurant_ids,
        restaurant_names=sorted({l["restaurant_name"] for l in lines}),
        address=user_destination(db, user),
        subtotal=totals["subtotal"],
        taxes=totals["taxes"],
        delivery_fee=totals["delivery_fee"],
        total=total,
        status=OrderStatus.PLACED.value,
        eta_minutes=cart_service.cart_eta_minutes(db, user, lines),
        status_history=[{
            "status": OrderStatus.PLACED.value,
            "at": _now().isoformat(),
            "note": "Order placed by customer.",
        }],
    )
    db.add(order)
    db.execute(
        CartItem.__table__.delete().where(CartItem.user_id == user.id)
    )
    db.commit()
    db.refresh(order)

    return {
        "ok": True,
        "order_id": order.id,
        "status": order.status,
        "total": order.total,
        "currency": "INR",
        "eta_minutes": order.eta_minutes,
        "items": order.items,
        "restaurants": order.restaurant_names,
        "address": order.address,
        "placed_at": order.created_at.isoformat(),
        "message": f"Order {order.id} placed. Estimated arrival in {order.eta_minutes} minutes.",
        "next_step": "track_order",
    }


# --------------------------------------------------------------------------- #
# Read / track
# --------------------------------------------------------------------------- #
def order_to_dict(order: Order) -> dict:
    return {
        "order_id": order.id,
        "status": order.status,
        "items": order.items,
        "restaurants": order.restaurant_names,
        "restaurant_ids": order.restaurant_ids,
        "address": order.address,
        "subtotal": order.subtotal,
        "taxes": order.taxes,
        "delivery_fee": order.delivery_fee,
        "total": order.total,
        "currency": "INR",
        "eta_minutes": order.eta_minutes,
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
        "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
        "cancel_reason": order.cancel_reason,
        "status_history": order.status_history or [],
        "can_cancel": order.status not in NON_CANCELLABLE,
        "confirmation_id": order.confirmation_id,
    }


def track_order(db: Session, user: User, order_id: str) -> dict:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        return _fail("order_not_found", f"No order '{order_id}' for this user.")
    payload = order_to_dict(order)
    timeline = [
        {"status": s, "reached": any(h["status"] == s for h in payload["status_history"])}
        for s in [
            OrderStatus.PLACED.value,
            OrderStatus.ACCEPTED.value,
            OrderStatus.PREPARING.value,
            OrderStatus.OUT_FOR_DELIVERY.value,
            OrderStatus.DELIVERED.value,
        ]
    ]
    payload.update({"ok": True, "timeline": timeline})
    return payload


def list_orders(db: Session, user: User, limit: int = 50) -> dict:
    orders = db.scalars(
        select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc()).limit(limit)
    ).all()
    return {"ok": True, "count": len(orders), "orders": [order_to_dict(o) for o in orders]}


# --------------------------------------------------------------------------- #
# Cancel
# --------------------------------------------------------------------------- #
def cancel_order(db: Session, user: User, order_id: str, reason: str = "") -> dict:
    order = db.get(Order, order_id)
    if order is None or order.user_id != user.id:
        return _fail("order_not_found", f"No order '{order_id}' for this user.")
    if order.status in NON_CANCELLABLE:
        return _fail(
            "not_cancellable",
            f"Order {order.id} is {order.status} and can no longer be cancelled.",
            status=order.status,
        )
    previous = order.status
    order.status = OrderStatus.CANCELLED.value
    order.cancelled_at = _now()
    order.cancel_reason = reason or "Cancelled by customer"
    order.status_history = list(order.status_history or []) + [{
        "status": OrderStatus.CANCELLED.value,
        "at": _now().isoformat(),
        "note": order.cancel_reason,
        "from": previous,
    }]
    db.commit()
    db.refresh(order)
    return {
        "ok": True,
        "order_id": order.id,
        "status": order.status,
        "cancelled_at": order.cancelled_at.isoformat(),
        "reason": order.cancel_reason,
        "message": f"Order {order.id} cancelled.",
    }


# --------------------------------------------------------------------------- #
# Lifecycle simulator
# --------------------------------------------------------------------------- #
SIMULATION_SEQUENCE = [
    OrderStatus.ACCEPTED.value,
    OrderStatus.PREPARING.value,
    OrderStatus.OUT_FOR_DELIVERY.value,
    OrderStatus.DELIVERED.value,
]


def advance_order(db: Session, order: Order) -> str | None:
    """Move one order to its next valid status. Returns the new status."""
    allowed = ORDER_TRANSITIONS.get(order.status, [])
    nxt = next((s for s in SIMULATION_SEQUENCE if s in allowed), None)
    if nxt is None:
        return None
    order.status = nxt
    order.status_history = list(order.status_history or []) + [{
        "status": nxt,
        "at": _now().isoformat(),
        "note": f"Order {nxt.replace('_', ' ').lower()}.",
    }]
    return nxt


def simulate_tick(db: Session, limit: int = 25) -> list[dict]:
    """Advance every in-flight order by one step."""
    active_statuses = [
        OrderStatus.PLACED.value,
        OrderStatus.ACCEPTED.value,
        OrderStatus.PREPARING.value,
        OrderStatus.OUT_FOR_DELIVERY.value,
    ]
    orders = db.scalars(
        select(Order).where(Order.status.in_(active_statuses)).order_by(Order.created_at).limit(limit)
    ).all()
    advanced: list[dict] = []
    for order in orders:
        new_status = advance_order(db, order)
        if new_status:
            advanced.append({"order_id": order.id, "status": new_status})
    db.commit()
    return advanced
