"""Order routes: placement, history, tracking (incl. SSE) and cancellation."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentUser, DbSession
from app.db.base import SessionLocal
from app.schemas.models import CancelOrderRequest, PlaceOrderRequest
from app.services import orders as order_service

router = APIRouter(prefix="/orders", tags=["orders"])

_ORDER_ERROR_STATUS = {
    "confirmation_required": status.HTTP_400_BAD_REQUEST,
    "invalid_confirmation": status.HTTP_404_NOT_FOUND,
    "forbidden": status.HTTP_403_FORBIDDEN,
    "confirmation_already_used": status.HTTP_409_CONFLICT,
    "confirmation_invalid": status.HTTP_409_CONFLICT,
    "confirmation_expired": status.HTTP_409_CONFLICT,
    "cart_changed": status.HTTP_409_CONFLICT,
    "cart_empty": status.HTTP_400_BAD_REQUEST,
    "safety_violation": 422,
    "restaurant_unavailable": status.HTTP_409_CONFLICT,
    "high_value_approval_required": status.HTTP_402_PAYMENT_REQUIRED,
    "budget_exceeded": status.HTTP_402_PAYMENT_REQUIRED,
    "order_not_found": status.HTTP_404_NOT_FOUND,
    "not_cancellable": status.HTTP_409_CONFLICT,
}


def _raise_for(result: dict) -> None:
    code = result.get("error", {}).get("code", "")
    raise HTTPException(
        status_code=_ORDER_ERROR_STATUS.get(code, status.HTTP_400_BAD_REQUEST),
        detail=result["error"],
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def place_order(payload: PlaceOrderRequest, user: CurrentUser, db: DbSession) -> dict:
    result = order_service.place_order(
        db, user, payload.confirmation_id,
        approve_over_threshold=payload.approve_over_threshold,
        allow_over_budget=payload.allow_over_budget,
    )
    if not result["ok"]:
        _raise_for(result)
    return result


@router.get("")
def list_orders(
    user: CurrentUser, db: DbSession, limit: int = Query(default=50, ge=1, le=200)
) -> dict:
    return order_service.list_orders(db, user, limit)


@router.get("/{order_id}")
def get_order(order_id: str, user: CurrentUser, db: DbSession) -> dict:
    result = order_service.track_order(db, user, order_id)
    if not result["ok"]:
        _raise_for(result)
    return result


@router.post("/{order_id}/cancel")
def cancel_order(
    order_id: str, payload: CancelOrderRequest, user: CurrentUser, db: DbSession
) -> dict:
    result = order_service.cancel_order(db, user, order_id, payload.reason)
    if not result["ok"]:
        _raise_for(result)
    return result


@router.get("/{order_id}/events")
async def order_events(
    order_id: str,
    user: CurrentUser,
    db: DbSession,
    poll_seconds: float = Query(default=2.0, ge=0.5, le=30),
    max_events: int = Query(default=120, ge=1, le=600),
) -> StreamingResponse:
    """Server-Sent Events stream of order status changes.

    The simulator advances orders in the background; this endpoint pushes each
    change as it happens, then closes when the order reaches a terminal state.
    """
    initial = order_service.track_order(db, user, order_id)
    if not initial["ok"]:
        _raise_for(initial)

    user_id = user.id

    async def event_stream():
        last_status: str | None = None
        sent = 0
        terminal = {"DELIVERED", "CANCELLED"}
        while sent < max_events:
            session = SessionLocal()
            try:
                from app.db.models import User

                live_user = session.get(User, user_id)
                if live_user is None:
                    yield "event: error\ndata: {\"code\":\"user_gone\"}\n\n"
                    return
                snapshot = order_service.track_order(session, live_user, order_id)
            finally:
                session.close()

            if not snapshot.get("ok"):
                yield f"event: error\ndata: {json.dumps(snapshot.get('error', {}))}\n\n"
                return

            if snapshot["status"] != last_status:
                last_status = snapshot["status"]
                payload = {
                    "order_id": snapshot["order_id"],
                    "status": snapshot["status"],
                    "eta_minutes": snapshot["eta_minutes"],
                    "timeline": snapshot["timeline"],
                    "updated_at": snapshot["updated_at"],
                }
                yield f"event: status\ndata: {json.dumps(payload)}\n\n"
                sent += 1
                if snapshot["status"] in terminal:
                    yield "event: done\ndata: {}\n\n"
                    return
            await asyncio.sleep(poll_seconds)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
