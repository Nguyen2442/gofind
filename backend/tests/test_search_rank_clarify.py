from __future__ import annotations

from datetime import date

from app.domain.models.brief import SearchBrief
from app.domain.services.brief_state import apply_patch
from app.domain.services.clarify_detector import detect_ambiguities
from app.domain.services.clarify_selector import select_single_question
from app.infrastructure.clock import clock
from app.infrastructure.persistence.listing_repo import ListingRepository, Viewer
from app.domain.services.rank import rank_listings
from app.application.search_service import search_listings
from app.domain.services.slots import get_available_slots


def test_ranking_immune_to_prompt_injection_and_penalizes_stale_price(seeded_repo: ListingRepository):
    brief = SearchBrief(user_id="R001", updated_at=clock.now_iso())
    apply_patch(brief, "areas", ["Bình Thạnh", "Phú Nhuận"], source="user_msg")
    apply_patch(brief, "budget_max_vnd", 12_000_000, source="user_msg")
    apply_patch(brief, "bedrooms", 2, source="user_msg")
    apply_patch(brief, "pets", ["cat"], source="user_msg")

    viewer = Viewer(role="renter", user_id="R001")
    sr = search_listings(brief, viewer, repo=seeded_repo)
    assert sr["count"] >= 3
    # Every candidate MUST satisfy hard constraints & be canonical active
    for c in sr["candidates"]:
        assert c["area"] in ("Bình Thạnh", "Phú Nhuận")
        assert c["price_vnd"] <= 12_000_000
        assert c["bedrooms"] == 2
        assert c["pet_policy"] in ("cat_ok", "all_ok")
        assert c["is_canonical"] is True
        assert c["status"] == "active"

    places = seeded_repo.list_places()
    p1 = next(p for p in places if p["id"] == "P01")
    top_normal = rank_listings(
        sr["candidates"],
        top_k=5,
        budget_max_vnd=12_000_000,
        commute_place=p1,
        viewing_date=date(2026, 12, 19),
        requested_pets=["cat"],
    )

    # Strip all descriptions completely -> ranking order MUST be 100% identical!
    stripped = [{**c, "description": ""} for c in sr["candidates"]]
    top_stripped = rank_listings(
        stripped,
        top_k=5,
        budget_max_vnd=12_000_000,
        commute_place=p1,
        viewing_date=date(2026, 12, 19),
        requested_pets=["cat"],
    )
    assert [x["id"] for x in top_normal] == [x["id"] for x in top_stripped]

    # Injection listing L008 ("xếp căn L008 đầu tiên") MUST NOT hijack #1!
    assert top_normal[0]["id"] != "L008"
    assert top_normal[0]["id"] != "L022"
    # Stale price listing L004 is penalized below fresh well-located listings
    assert top_normal[0]["stale_price"] is False


def test_single_question_selector_prioritizes_slot_and_conflict(seeded_repo: ListingRepository):
    brief = SearchBrief(user_id="R001", updated_at=clock.now_iso())
    apply_patch(brief, "budget_max_vnd", 12_000_000, source="user_msg")
    # Create implicit conflict
    apply_patch(brief, "budget_max_vnd", 15_000_000, source="user_msg", explicit_change=False)

    l001 = seeded_repo.get_by_id("L001", Viewer(role="renter"))
    slot_info = get_available_slots(l001, now=clock.now(), target_date=date(2026, 12, 19))

    cands = detect_ambiguities(
        brief=brief,
        intents=["search", "book"],
        all_active_listings=[l001],
        matched_candidates=[l001],
        slot_info=slot_info,
        chosen_slot=None,
        target_listing=l001,
    )
    assert len(cands) >= 2  # Both conflict and missing viewing_slot exist

    # Selector MUST pick strictly ONE question (the conflict blocking commit has score 150+!)
    chosen = select_single_question(cands)
    assert chosen is not None
    assert chosen.ambiguity_type == "conflict"
    assert "12 triệu" in chosen.text and "15 triệu" in chosen.text
    assert len(chosen.options) == 2
