from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import config
from app.domain.models.viewer import Viewer
from app.domain.services.clarify_detector import format_slot_vi
from app.domain.services.prompts import build_fallback_owner_draft
from app.domain.services.property_insights import (
    build_side_by_side_comparison,
    compute_market_benchmark,
    compute_nearest_places,
    compute_trust_passport,
    extract_cost_profile,
)
from app.domain.services.slots import get_available_slots
from app.infrastructure.actions.gateway import action_gateway
from app.infrastructure.clock import clock
from app.infrastructure.persistence.brief_store import brief_store
from app.infrastructure.persistence.db import db
from app.infrastructure.persistence.listing_repo import listing_repo
from app.infrastructure.persistence.session_store import session_store
from app.interfaces.http.deps import get_viewer

router = APIRouter(prefix="/api/listings", tags=["property-insights"])


class CompareRequest(BaseModel):
    listing_ids: list[str] = Field(min_length=2, max_length=4)


class QuickBookRequest(BaseModel):
    slot: str
    session_id: str | None = None


@router.post("/compare")
def post_compare_listings(
    body: CompareRequest, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    """Side-by-side decision matrix for 2-4 apartments (0 LLM tokens, viewer-masked)."""
    unique_ids = list(dict.fromkeys(x.strip() for x in body.listing_ids if x and x.strip()))
    if len(unique_ids) < 2:
        raise HTTPException(status_code=422, detail="Cần chọn ít nhất 2 căn hộ khác nhau để so sánh.")

    chosen: list[dict[str, Any]] = []
    for lid in unique_ids:
        item = listing_repo.get_by_id(lid, viewer)
        if not item:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy căn hộ {lid}.")
        chosen.append(item)

    all_canon = listing_repo.list_all(viewer, only_active=True, only_canonical=True)
    places = listing_repo.list_places()
    uid = viewer.user_id or config.DEFAULT_USER_ID
    mem = brief_store.get_or_create(uid)
    saved_p = mem.brief.get_value("commute_place")
    commute_p = next(
        (
            p
            for p in places
            if saved_p and p["id"] == (saved_p.get("id") if isinstance(saved_p, dict) else saved_p)
        ),
        None,
    )

    result = build_side_by_side_comparison(
        chosen, all_canon, places, commute_place=commute_p
    )
    return {
        "viewer": {"role": viewer.role, "user_id": viewer.user_id},
        **result,
    }


@router.get("/{listing_id}/insights")
def get_listing_insights(
    listing_id: str, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    """
    Instant 0-token Property Detail Drawer payload:
    - Role-masked listing DTO
    - True monthly cost breakdown & move-in cash estimator
    - District + bedroom market benchmark (min/median/max from live DB)
    - Transparency & anti-scam Trust Passport
    - 3 nearest HCMC landmarks
    - Live unbooked future viewing slots
    """
    item = listing_repo.get_by_id(listing_id, viewer)
    if not item:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy căn hộ {listing_id}.")

    all_canon = listing_repo.list_all(viewer, only_active=True, only_canonical=True)
    places = listing_repo.list_places()
    cost = extract_cost_profile(item)
    market = compute_market_benchmark(item, all_canon)
    trust = compute_trust_passport(item, market, cost)
    nearest = compute_nearest_places(item, places, limit=3)

    booked_map = action_gateway.get_booked_slots_map()
    slot_info = get_available_slots(
        item, now=clock.now(), booked_slots=booked_map.get(listing_id, set())
    )

    uid = viewer.user_id or config.DEFAULT_USER_ID
    mem = brief_store.get_or_create(uid)

    return {
        "viewer": {"role": viewer.role, "user_id": viewer.user_id},
        "listing": item,
        "cost_profile": cost,
        "market_benchmark": market,
        "trust_passport": trust,
        "nearest_places": nearest,
        "available_slots": slot_info.get("future_slots", []),
        "in_shortlist": listing_id in mem.shortlist,
        "is_contacted": listing_id in mem.contacted_ids,
    }


@router.post("/{listing_id}/quick-book")
def post_quick_book_proposal(
    listing_id: str, body: QuickBookRequest, viewer: Viewer = Depends(get_viewer)
) -> dict[str, Any]:
    """
    Proposes T2 confirmation cards (book_viewing + linked send_owner_message) from
    the Property Detail Drawer at 0 LLM tokens.
    NEVER executes directly — user MUST explicitly confirm via /api/actions/{id}/confirm!
    """
    item = listing_repo.get_by_id(listing_id, viewer)
    if not item:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy căn hộ {listing_id}.")

    uid = viewer.user_id or config.DEFAULT_USER_ID
    task_id = db.get_state("active_task_id", "T1")
    sess = session_store.get_or_create(body.session_id, uid)
    mem = brief_store.get_or_create(uid)

    book_card = action_gateway.propose(
        action_type="book_viewing",
        params={"listing_id": listing_id, "slot": body.slot, "renter_id": uid},
        session_id=sess.session_id,
        user_id=uid,
        task_id=task_id,
        viewer=viewer,
    )
    tpl = build_fallback_owner_draft(item["contact"]["name"], pets=mem.brief.get_value("pets"))
    filled = tpl.replace("{slot}", format_slot_vi(body.slot)).replace("{title}", item["title"])
    msg_card = action_gateway.propose(
        action_type="send_owner_message",
        params={"listing_id": listing_id, "renter_id": uid, "text": filled},
        session_id=sess.session_id,
        user_id=uid,
        task_id=task_id,
        draft_template=tpl,
        viewer=viewer,
    )
    action_gateway.link_actions(book_card["action_id"], msg_card["action_id"])
    book_card["linked_action_id"] = msg_card["action_id"]

    return {
        "session_id": sess.session_id,
        "pending_actions": [book_card, msg_card],
    }
