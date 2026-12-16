from __future__ import annotations

import json
from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app import config
from app.interfaces.http.deps import get_viewer
from app.domain.services.brief_state import mark_stale_criteria
from app.infrastructure.persistence.brief_store import brief_store
from app.infrastructure.clock import clock
from app.infrastructure.persistence.importer import DatasetPayload, import_dataset
from app.infrastructure.persistence.listing_repo import Viewer, listing_repo
from app.infrastructure.persistence.db import db
from app.infrastructure.llm.gateway import llm_gateway
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.llm.meter import token_meter
from app.infrastructure.persistence.session_store import session_store

router = APIRouter(prefix="/api", tags=["admin-and-listings"])


class RoleRequest(BaseModel):
    role: Literal["guest", "renter", "owner"]
    user_id: str | None = None


class ClockRequest(BaseModel):
    now_vn: str | None = None


class ClockShiftRequest(BaseModel):
    days: int = 0
    hours: int = 0


class TaskRequest(BaseModel):
    task_id: str


@router.get("/health")
def get_health(viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    active_task = db.get_state("active_task_id", "T1")
    return {
        "status": "ok",
        "now_vn": clock.now_iso(),
        "clock_overridden": clock.is_overridden(),
        "llm": key_vault.get_public_status(),
        "listings_count": listing_repo.count_listings(),
        "active_task_id": active_task,
        "task_totals": token_meter.get_task_totals(active_task),
        "viewer": {"role": viewer.role, "user_id": viewer.user_id},
        "owners": listing_repo.list_owners(),
    }


@router.get("/listings")
def get_listings(
    only_active: bool = False, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    """Always reads through ListingRepository(viewer) so phone masking is enforced at data layer."""
    items = listing_repo.list_all(viewer, only_active=only_active)
    return {
        "viewer": {"role": viewer.role, "user_id": viewer.user_id},
        "count": len(items),
        "places": listing_repo.list_places(),
        "listings": items,
    }


@router.get("/listings/{listing_id}")
def get_listing(listing_id: str, viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    item = listing_repo.get_by_id(listing_id, viewer)
    if not item:
        raise HTTPException(status_code=404, detail="Không tìm thấy tin đăng.")
    return item


@router.post("/admin/listings")
def admin_import_listings(
    payload: DatasetPayload,
    mode: Literal["append", "replace"] = Query(default="replace"),
) -> dict[str, Any]:
    stats = import_dataset(payload, mode=mode)
    llm_gateway.clear_cache()
    return {
        "mode": mode,
        **stats,
        "total_listings": listing_repo.count_listings(),
        "owners": listing_repo.list_owners(),
    }


@router.post("/admin/listings/seed")
def admin_seed_sample() -> dict[str, Any]:
    if not config.SAMPLE_DATA_PATH.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy file dữ liệu mẫu.")
    raw = json.loads(config.SAMPLE_DATA_PATH.read_text(encoding="utf-8"))
    stats = import_dataset(raw, mode="replace")
    llm_gateway.clear_cache()
    return {
        "mode": "replace",
        **stats,
        "total_listings": listing_repo.count_listings(),
        "owners": listing_repo.list_owners(),
    }


@router.post("/admin/session/new")
def admin_new_session(viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    """Starts a fresh chat session while PRESERVING user Search Brief & memory."""
    uid = viewer.user_id or config.DEFAULT_USER_ID
    mem = brief_store.get_or_create(uid)
    staled = mark_stale_criteria(mem.brief, clock.now())
    if staled:
        brief_store.save(mem)
    new_sess = session_store.create(user_id=uid)
    return {
        "session_id": new_sess.session_id,
        "preserved_brief_compact": mem.brief.compact(),
        "staled_fields": staled,
    }


@router.post("/admin/reset")
def admin_reset(keep_listings: bool = Query(default=True)) -> dict[str, Any]:
    """
    Clears ALL conversation/user/plan/audit/token state.
    Keeps BYOK API key in RAM (cleared only via DELETE /api/settings/llm/key).
    """
    with db.transaction(immediate=True) as conn:
        for tbl in (
            "messages",
            "sessions",
            "user_memory",
            "subtasks",
            "plans",
            "pending_actions",
            "bookings",
            "outbox",
            "audit_log",
            "llm_calls",
        ):
            conn.execute(f"DELETE FROM {tbl}")
        if not keep_listings:
            conn.execute("DELETE FROM listings")
            conn.execute("DELETE FROM places")
    llm_gateway.clear_cache()
    new_sess = session_store.create(user_id=config.DEFAULT_USER_ID)
    return {
        "reset": True,
        "keep_listings": keep_listings,
        "session_id": new_sess.session_id,
        "listings_count": listing_repo.count_listings(),
    }


@router.put("/admin/role")
def admin_set_role(body: RoleRequest) -> dict[str, Any]:
    uid = body.user_id
    if body.role == "renter" and not uid:
        uid = config.DEFAULT_USER_ID
    elif body.role == "guest":
        uid = None
    elif body.role == "owner" and not uid:
        owners = listing_repo.list_owners()
        uid = owners[0]["owner_id"] if owners else "U045"
    val = {"role": body.role, "user_id": uid}
    db.set_state("active_role", val)
    return {"viewer": val, "owners": listing_repo.list_owners()}


@router.put("/admin/clock")
def admin_set_clock(body: ClockRequest) -> dict[str, Any]:
    try:
        clock.set_override(body.now_vn)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=f"Định dạng thời gian không hợp lệ: {e}")
    db.set_state("clock_override", body.now_vn)
    return {
        "now_vn": clock.now_iso(),
        "clock_overridden": clock.is_overridden(),
    }


@router.post("/admin/clock/shift")
def admin_shift_clock(body: ClockShiftRequest) -> dict[str, Any]:
    """Convenience time-travel helper (e.g. +31 days) for testing Brief TTL staleness & stale listing prices."""
    target = clock.now() + timedelta(days=body.days, hours=body.hours)
    iso = target.isoformat(timespec="seconds")
    clock.set_override(iso)
    db.set_state("clock_override", iso)
    return {
        "now_vn": clock.now_iso(),
        "clock_overridden": clock.is_overridden(),
        "shifted_days": body.days,
        "shifted_hours": body.hours,
    }


@router.put("/admin/task")
def admin_set_task(body: TaskRequest) -> dict[str, Any]:
    tid = body.task_id.strip()
    if not tid:
        raise HTTPException(status_code=422, detail="Mã nhiệm vụ không được rỗng.")
    db.set_state("active_task_id", tid)
    return {
        "active_task_id": tid,
        "task_totals": token_meter.get_task_totals(tid),
    }
