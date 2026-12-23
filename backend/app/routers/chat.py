"""SSE streaming chat and session history endpoints for Twiggy Genie."""

from __future__ import annotations

import json
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.app.agent.genie import get_session_history, stream_chat
from backend.app.deps import get_current_user
from backend.models import User

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatStreamRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


def _format_sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/stream")
async def chat_stream(
    payload: ChatStreamRequest,
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Stream Genie agent responses and tool events over Server-Sent Events."""
    session_id = payload.session_id or str(uuid.uuid4())

    async def event_generator():
        try:
            async for event_name, data in stream_chat(
                user=current_user,
                message=payload.message,
                session_id=session_id,
            ):
                yield _format_sse(event_name, data)
        except Exception as exc:
            yield _format_sse("error", {"message": str(exc)})
            yield _format_sse("done", {"session_id": session_id, "reply": ""})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/history")
def chat_history(
    session_id: str = Query(...),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Restore conversation history for the authenticated user and session_id."""
    return {
        "session_id": session_id,
        "messages": get_session_history(current_user.id, session_id),
    }
