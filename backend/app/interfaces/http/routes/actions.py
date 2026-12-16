from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.infrastructure.persistence.audit import list_audit_logs
from app.infrastructure.actions.gateway import action_gateway
from app.interfaces.http.deps import get_viewer
from app.infrastructure.persistence.listing_repo import Viewer

router = APIRouter(prefix="/api", tags=["actions"])


class ReviseActionRequest(BaseModel):
    params: dict[str, Any]


class ConfirmActionRequest(BaseModel):
    confirmation_token: str
    params_hash: str


@router.patch("/actions/{action_id}")
def patch_action(
    action_id: str, body: ReviseActionRequest, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    return action_gateway.revise(
        action_id=action_id, new_params=body.params, viewer=viewer
    )


@router.post("/actions/{action_id}/confirm")
def post_confirm_action(
    action_id: str, body: ConfirmActionRequest, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    return action_gateway.confirm(
        action_id=action_id,
        confirmation_token=body.confirmation_token,
        params_hash=body.params_hash,
        viewer=viewer,
    )


@router.post("/actions/{action_id}/cancel")
def post_cancel_action(action_id: str) -> dict[str, Any]:
    return action_gateway.cancel(action_id=action_id)


@router.get("/audit")
def get_audit() -> dict[str, Any]:
    return {
        "audit_log": list_audit_logs(),
        **action_gateway.list_bookings_and_outbox(),
    }
