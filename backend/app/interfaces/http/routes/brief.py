from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.config import DEFAULT_USER_ID
from app.domain.models.brief import BRIEF_FIELDS, FIELD_LABELS_VI
from app.domain.models.viewer import Viewer
from app.domain.services.brief_state import apply_patch, confirm_criterion, delete_criterion
from app.infrastructure.clock import clock
from app.infrastructure.persistence.brief_store import brief_store
from app.interfaces.http.deps import get_viewer

router = APIRouter(prefix="/api/brief", tags=["brief"])


class CriterionUpdateRequest(BaseModel):
    value: Any
    match: str | None = None


def _user_id_for_brief(viewer: Viewer) -> str:
    return viewer.user_id or DEFAULT_USER_ID


@router.get("")
def get_brief(viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    rec = brief_store.get_or_create(_user_id_for_brief(viewer))
    return {
        "user_id": rec.user_id,
        "brief": rec.brief.model_dump(),
        "compact": rec.brief.compact(),
        "field_labels": FIELD_LABELS_VI,
        "shortlist": rec.shortlist,
        "seen_count": len(rec.seen_listing_ids),
        "last_search_at": rec.last_search_at,
    }


@router.patch("/criteria/{field}")
def patch_criterion(
    field: str, body: CriterionUpdateRequest, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    if field not in BRIEF_FIELDS:
        raise HTTPException(status_code=400, detail=f"Tiêu chí không hợp lệ: {field}")
    rec = brief_store.get_or_create(_user_id_for_brief(viewer))
    apply_patch(
        rec.brief,
        field,
        body.value,
        source="ui_edit",
        evidence="Sửa trực tiếp trên Search Brief",
        explicit_change=True,
        match=body.match,
        now_iso=clock.now_iso(),
    )
    brief_store.save(rec)
    return {"brief": rec.brief.model_dump(), "compact": rec.brief.compact()}


@router.post("/criteria/{field}/confirm")
def post_confirm_criterion(field: str, viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    if field not in BRIEF_FIELDS:
        raise HTTPException(status_code=400, detail=f"Tiêu chí không hợp lệ: {field}")
    rec = brief_store.get_or_create(_user_id_for_brief(viewer))
    ok = confirm_criterion(rec.brief, field, by="ui_edit", now_iso=clock.now_iso())
    brief_store.save(rec)
    return {"confirmed": ok, "brief": rec.brief.model_dump(), "compact": rec.brief.compact()}


@router.delete("/criteria/{field}")
def del_criterion(field: str, viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    if field not in BRIEF_FIELDS:
        raise HTTPException(status_code=400, detail=f"Tiêu chí không hợp lệ: {field}")
    rec = brief_store.get_or_create(_user_id_for_brief(viewer))
    delete_criterion(rec.brief, field, by="ui_edit", now_iso=clock.now_iso())
    brief_store.save(rec)
    return {"brief": rec.brief.model_dump(), "compact": rec.brief.compact()}


@router.delete("")
def del_brief(viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    rec = brief_store.clear_brief(_user_id_for_brief(viewer))
    return {"brief": rec.brief.model_dump(), "compact": rec.brief.compact()}
