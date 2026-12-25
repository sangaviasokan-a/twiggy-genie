"""Chat routes: streaming Genie conversation + session history."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.agent.runtime import GenieAgent, get_or_create_session
from app.api.deps import CurrentUser, DbSession
from app.db.models import ChatMessage, ChatSession
from app.schemas.models import ChatRequest, ChatResponse

router = APIRouter(tags=["agent"])


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, user: CurrentUser, db: DbSession) -> ChatResponse:
    session = get_or_create_session(db, user, payload.session_id, payload.message)
    agent = GenieAgent(db, user)
    turn = agent.respond(payload.message, session)
    return ChatResponse(
        session_id=turn.session_id,
        reply=turn.reply,
        tool_calls=turn.tool_calls,
        cart=turn.cart,
        confirmation=turn.confirmation,
        order=turn.order,
        needs_clarification=turn.needs_clarification,
        mode=turn.mode,
    )


@router.post("/chat/stream")
def chat_stream(payload: ChatRequest, user: CurrentUser, db: DbSession) -> StreamingResponse:
    """SSE stream: session -> tool_call* -> token* -> final."""
    session = get_or_create_session(db, user, payload.session_id, payload.message)
    agent = GenieAgent(db, user)

    async def generator():
        async for chunk in agent.stream(payload.message, session):
            yield chunk

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/sessions")
def list_sessions(
    user: CurrentUser, db: DbSession, limit: int = Query(default=30, ge=1, le=100)
) -> dict:
    sessions = db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(ChatSession.updated_at.desc())
        .limit(limit)
    ).all()
    return {
        "count": len(sessions),
        "sessions": [
            {
                "id": s.id,
                "title": s.title,
                "created_at": s.created_at.isoformat(),
                "updated_at": s.updated_at.isoformat(),
                "message_count": len(s.messages),
            }
            for s in sessions
        ],
    }


@router.get("/sessions/{session_id}")
def get_session(session_id: str, user: CurrentUser, db: DbSession) -> dict:
    session = db.get(ChatSession, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "session_not_found", "message": "No such conversation for this user."},
        )
    return {
        "id": session.id,
        "title": session.title,
        "created_at": session.created_at.isoformat(),
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "tool_name": m.tool_name,
                "tool_payload": m.tool_payload,
                "created_at": m.created_at.isoformat(),
            }
            for m in session.messages
        ],
    }


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(session_id: str, user: CurrentUser, db: DbSession) -> None:
    session = db.get(ChatSession, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "session_not_found", "message": "No such conversation for this user."},
        )
    db.delete(session)
    db.commit()
