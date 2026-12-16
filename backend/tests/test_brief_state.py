from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.domain.services.brief_state import apply_patch, confirm_criterion, delete_criterion, mark_stale_criteria
from app.infrastructure.persistence.brief_store import BriefStore
from app.infrastructure.clock import clock

VN = ZoneInfo("Asia/Ho_Chi_Minh")


def test_inferred_never_auto_confirms(temp_db):
    store = BriefStore(temp_db)
    rec = store.get_or_create("U_TEST")

    # Apply inferred value
    apply_patch(
        rec.brief,
        "commute_place",
        {"id": "P01", "name": "Chợ Bến Thành"},
        source="inferred:task_compare",
        inferred=True,
    )
    assert rec.brief.criteria["commute_place"].status == "inferred"

    # Repeating inferred patch MUST NOT promote to confirmed
    apply_patch(
        rec.brief,
        "commute_place",
        {"id": "P01", "name": "Chợ Bến Thành"},
        source="inferred:repeat",
        inferred=True,
    )
    assert rec.brief.criteria["commute_place"].status == "inferred"

    # Explicit confirmation promotes to confirmed
    ok = confirm_criterion(rec.brief, "commute_place", by="ui_edit")
    assert ok is True
    assert rec.brief.criteria["commute_place"].status == "confirmed"


def test_implicit_conflict_vs_explicit_update(temp_db):
    store = BriefStore(temp_db)
    rec = store.get_or_create("U_TEST")

    # Confirm 12M
    apply_patch(
        rec.brief, "budget_max_vnd", 12_000_000, source="user_msg", evidence="tối đa 12 triệu"
    )
    assert rec.brief.criteria["budget_max_vnd"].status == "confirmed"
    assert rec.brief.criteria["budget_max_vnd"].value == 12_000_000

    # Implicit contradiction ("tầm 15 củ cũng được") -> MUST NOT overwrite, creates conflict
    res = apply_patch(
        rec.brief,
        "budget_max_vnd",
        15_000_000,
        source="user_msg",
        evidence="tầm 15 củ cũng được",
        explicit_change=False,
    )
    assert rec.brief.criteria["budget_max_vnd"].value == 12_000_000
    assert len(rec.brief.conflicts) == 1
    assert len(res.new_conflicts) == 1
    assert rec.brief.conflicts[0].confirmed_value == 12_000_000
    assert rec.brief.conflicts[0].candidate_value == 15_000_000

    # Explicit change ("đổi sang 15 triệu") -> overwrites, clears conflict, records history
    res2 = apply_patch(
        rec.brief,
        "budget_max_vnd",
        15_000_000,
        source="user_msg",
        evidence="đổi sang 15 triệu",
        explicit_change=True,
    )
    assert res2.brief_changed is True
    assert rec.brief.criteria["budget_max_vnd"].value == 15_000_000
    assert rec.brief.conflicts == []
    assert len(rec.brief.history) == 1
    assert rec.brief.history[0].old == 12_000_000
    assert rec.brief.history[0].new == 15_000_000


def test_stale_ttl_and_persistence_and_delete(temp_db):
    store = BriefStore(temp_db)
    rec = store.get_or_create("U_PERSIST")
    apply_patch(rec.brief, "areas", ["Bình Thạnh"], source="user_msg", evidence="Bình Thạnh")
    store.save(rec)

    # Reload from DB (simulating new session)
    reloaded = store.get_or_create("U_PERSIST")
    assert reloaded.brief.criteria["areas"].value == ["Bình Thạnh"]
    assert reloaded.brief.criteria["areas"].status == "confirmed"

    # Advance 40 days -> becomes stale
    future = clock.now() + timedelta(days=40)
    staled = mark_stale_criteria(reloaded.brief, future)
    assert "areas" in staled
    assert reloaded.brief.criteria["areas"].status == "stale"

    # Delete -> missing
    assert delete_criterion(reloaded.brief, "areas", by="ui_edit") is True
    assert reloaded.brief.criteria["areas"].status == "missing"
    assert reloaded.brief.criteria["areas"].value is None
    assert reloaded.brief.compact() == "empty"
