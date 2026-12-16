from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app import config
from app.application.history_scenarios import list_history_scenarios, load_history_scenario
from app.domain.models.brief import FIELD_LABELS_VI
from app.domain.models.viewer import Viewer
from app.domain.security.masking import scrub_phones_in_obj
from app.infrastructure.actions.gateway import action_gateway
from app.infrastructure.persistence.brief_store import brief_store
from app.infrastructure.persistence.listing_repo import listing_repo
from app.infrastructure.persistence.session_store import session_store
from app.interfaces.http.deps import get_viewer

router = APIRouter(prefix="/api/history", tags=["user-history"])


class LoadScenarioRequest(BaseModel):
    switch_viewer: bool = True


def _resolve_target_user(viewer: Viewer, user_id: str | None = None) -> str:
    if user_id and user_id.strip():
        return user_id.strip()
    return viewer.user_id or config.DEFAULT_USER_ID


def _mask_messages_for_viewer(
    messages: list[dict[str, Any]], viewer: Viewer
) -> list[dict[str, Any]]:
    if viewer.role == "owner":
        return messages
    return scrub_phones_in_obj(messages)


@router.get("/users")
def get_history_users(viewer: Viewer = Depends(get_viewer)) -> dict[str, Any]:
    return {
        "viewer": {"role": viewer.role, "user_id": viewer.user_id},
        "users": brief_store.list_users(),
    }


@router.get("/overview")
def get_history_overview(
    user_id: str | None = Query(default=None),
    viewer: Viewer = Depends(get_viewer),
) -> dict[str, Any]:
    uid = _resolve_target_user(viewer, user_id)
    mem = brief_store.get_or_create(uid)
    sessions = session_store.list_sessions(user_id=uid, limit=50)
    act = action_gateway.list_bookings_and_outbox(user_id=uid)

    def _hydrate(ids: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for lid in ids:
            item = listing_repo.get_by_id(lid, viewer)
            if item:
                out.append(item)
        return out

    shortlist_items = _hydrate(mem.shortlist)
    seen_items = _hydrate(mem.seen_listing_ids)
    contacted_items = _hydrate(mem.contacted_ids)

    # Enrich bookings & outbox with masked listing title/area
    bookings_enriched: list[dict[str, Any]] = []
    for b in act["bookings"]:
        item = listing_repo.get_by_id(b["listing_id"], viewer)
        bookings_enriched.append(
            {
                **b,
                "listing_title": item["title"] if item else b["listing_id"],
                "listing_area": item["area"] if item else "",
                "price_vnd": item["price_vnd"] if item else None,
            }
        )

    outbox_enriched: list[dict[str, Any]] = []
    for o in act["outbox"]:
        item = listing_repo.get_by_id(o["listing_id"], viewer)
        outbox_enriched.append(
            scrub_phones_in_obj(
                {
                    **o,
                    "listing_title": item["title"] if item else o["listing_id"],
                    "owner_name": item["contact"]["name"] if item else o["owner_id"],
                }
            )
        )

    statuses = [c.status for c in mem.brief.criteria.values()]
    return {
        "user_id": uid,
        "viewer": {"role": viewer.role, "user_id": viewer.user_id},
        "field_labels": FIELD_LABELS_VI,
        "memory": {
            "brief": mem.brief.model_dump(),
            "compact": mem.brief.compact(),
            "shortlist": mem.shortlist,
            "seen_listing_ids": mem.seen_listing_ids,
            "contacted_ids": mem.contacted_ids,
            "last_search_at": mem.last_search_at,
            "shortlist_listings": shortlist_items,
            "seen_listings": seen_items,
            "contacted_listings": contacted_items,
        },
        "sessions": sessions,
        "bookings": bookings_enriched,
        "outbox": outbox_enriched,
        "brief_history": [h.model_dump() for h in reversed(mem.brief.history)],
        "stats": {
            "sessions_count": len(sessions),
            "total_turns": sum(int(s.get("turn_count") or 0) for s in sessions),
            "seen_count": len(mem.seen_listing_ids),
            "shortlist_count": len(mem.shortlist),
            "contacted_count": len(mem.contacted_ids),
            "bookings_count": len(bookings_enriched),
            "outbox_count": len(outbox_enriched),
            "brief_version": mem.brief.version,
            "confirmed_count": statuses.count("confirmed"),
            "inferred_count": statuses.count("inferred"),
            "stale_count": statuses.count("stale"),
            "conflicts_count": len(mem.brief.conflicts),
        },
    }


@router.get("/sessions/{session_id}")
def get_session_detail(
    session_id: str, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    sess = session_store.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên hội thoại.")
    msgs = _mask_messages_for_viewer(session_store.list_messages(session_id), viewer)
    return {
        "session_id": sess["session_id"],
        "user_id": sess["user_id"],
        "state": sess["state"].model_dump(),
        "created_at": sess["created_at"],
        "updated_at": sess["updated_at"],
        "messages": msgs,
    }


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str) -> dict[str, Any]:
    deleted = session_store.delete(session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên hội thoại.")
    return {"deleted": True, "session_id": session_id}


@router.post("/shortlist/{listing_id}")
def post_toggle_shortlist(
    listing_id: str,
    user_id: str | None = Query(default=None),
    viewer: Viewer = Depends(get_viewer),
) -> dict[str, Any]:
    if not listing_repo.get_by_id(listing_id, viewer):
        raise HTTPException(status_code=404, detail=f"Không tìm thấy tin đăng {listing_id}.")
    uid = _resolve_target_user(viewer, user_id)
    added, rec = brief_store.toggle_shortlist(uid, listing_id)
    return {
        "user_id": uid,
        "listing_id": listing_id,
        "in_shortlist": added,
        "shortlist": rec.shortlist,
    }


@router.delete("/seen")
def delete_seen_history(
    user_id: str | None = Query(default=None),
    viewer: Viewer = Depends(get_viewer),
) -> dict[str, Any]:
    uid = _resolve_target_user(viewer, user_id)
    rec = brief_store.clear_seen(uid)
    return {
        "user_id": uid,
        "seen_count": len(rec.seen_listing_ids),
        "cleared": True,
    }


@router.get("/scenarios")
def get_scenarios() -> dict[str, Any]:
    return {"scenarios": list_history_scenarios()}


@router.post("/scenarios/{scenario_id}/load")
def post_load_scenario(
    scenario_id: str,
    body: LoadScenarioRequest | None = None,
) -> dict[str, Any]:
    switch_viewer = body.switch_viewer if body is not None else True
    try:
        return load_history_scenario(scenario_id, switch_viewer=switch_viewer)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
