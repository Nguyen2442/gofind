from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.domain.security.masking import scrub_phones_in_obj
from app.interfaces.http.deps import get_viewer
from app.infrastructure.persistence.listing_repo import Viewer
from app.infrastructure.persistence.session_store import session_store
from app.application.turn_pipeline import turn_pipeline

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
def get_session_messages(
    session_id: str, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    msgs = session_store.list_messages(session_id)
    if viewer.role != "owner":
        msgs = scrub_phones_in_obj(msgs)
    return {
        "session_id": session_id,
        "messages": msgs,
    }
