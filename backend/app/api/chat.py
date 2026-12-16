from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_viewer
from app.data.repository import Viewer
from app.pipeline.session import session_store
from app.pipeline.turn import turn_pipeline

router = APIRouter(prefix="/api", tags=["chat"])


class ChatRequest(BaseModel):
    session_id: str | None = None
    text: str | None = None
    quick_reply: dict[str, Any] | None = None


@router.post("/chat")
async def post_chat(req: ChatRequest, viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    return await turn_pipeline.handle_turn(
        session_id=req.session_id,
        text=req.text,
        quick_reply=req.quick_reply,
        viewer=viewer,
    )


@router.get("/sessions/{session_id}/messages")
def get_session_messages(session_id: str) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "messages": session_store.list_messages(session_id),
    }
