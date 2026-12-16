from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.domain.models.brief import BriefConflict, SearchBrief
from app.domain.services.brief_state import apply_patch
from app.domain.services.fastpath import has_residual_meaning, try_fastpath
from app.infrastructure.persistence.session_store import SessionState

VN = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 12, 16, 14, 0, tzinfo=VN)


def _fresh_brief() -> SearchBrief:
    b = SearchBrief(user_id="R001", updated_at=NOW.isoformat())
    b.ensure_all_fields()
    return b


def test_fp1_quick_reply_always_matches():
    qr = {"kind": "select_slot", "field": "viewing_slot", "value": "2026-12-19T09:00:00+07:00"}
    res = try_fastpath(
        text_redacted=None, quick_reply=qr, brief=_fresh_brief(), session=SessionState(session_id="s1", user_id="R001"), now=NOW
    )
    assert res == {"type": "quick_reply", "payload": qr}


@pytest.mark.parametrize(
    "msg",
    [
        "Có căn nào mới không?",
        "có căn nào mới không ạ",
        "tin mới đăng không bạn",
        "xem giúp mình căn mới với",
    ],
)
def test_fp2_search_new_clean_matches(msg: str):
    res = try_fastpath(
        text_redacted=msg,
        quick_reply=None,
        brief=_fresh_brief(),
        session=SessionState(session_id="s1", user_id="R001"),
        now=NOW,
    )
    assert res is not None and res["type"] == "search_new"


@pytest.mark.parametrize(
    "msg",
    [
        "Có căn nào mới ở Quận 7 không?",
        "Có căn nào mới dưới 9 triệu không?",
        "Có căn nào mới nuôi chó được không?",
    ],
)
def test_fp2_residual_guard_escalates_extra_constraints(msg: str):
    """Residual Guard MUST reject FastPath when user adds new criteria/nuance!"""
    res = try_fastpath(
        text_redacted=msg,
        quick_reply=None,
        brief=_fresh_brief(),
        session=SessionState(session_id="s1", user_id="R001"),
        now=NOW,
    )
    assert res is None


@pytest.mark.parametrize(
    "msg,expected_idx",
    [
        ("Căn thứ 2 đi", 1),
        ("chọn căn số 1 giúp mình", 0),
        ("căn đầu tiên nhé", 0),
        ("căn cuối đi ạ", -1),
        ("căn thứ 3", 2),
    ],
)
def test_fp3_ordinal_clean_matches(msg: str, expected_idx: int):
    res = try_fastpath(
        text_redacted=msg,
        quick_reply=None,
        brief=_fresh_brief(),
        session=SessionState(session_id="s1", user_id="R001", last_results=["L001", "L002", "L003"]),
        now=NOW,
    )
    assert res is not None
    assert res["type"] == "select_ordinal"
    assert res["index"] == expected_idx


def test_fp3_residual_guard_escalates_ordinal_with_extra_request():
    """'Căn thứ 2 đi nhưng hỏi chủ phí gửi xe' MUST escalate to NLU, NOT drop custom note!"""
    res = try_fastpath(
        text_redacted="Căn thứ 2 đi nhưng hỏi chủ xem có chỗ để xe không",
        quick_reply=None,
        brief=_fresh_brief(),
        session=SessionState(session_id="s1", user_id="R001", last_results=["L001", "L002"]),
        now=NOW,
    )
    assert res is None


@pytest.mark.parametrize(
    "msg,expected_field",
    [
        ("Quên ngân sách đi", "budget_max_vnd"),
        ("xóa tiêu chí thú cưng giúp mình", "pets"),
        ("bỏ khu vực đi nhé", "areas"),
        ("xóa phòng ngủ", "bedrooms"),
    ],
)
def test_fp4_forget_criterion(msg: str, expected_field: str):
    res = try_fastpath(
        text_redacted=msg,
        quick_reply=None,
        brief=_fresh_brief(),
        session=SessionState(session_id="s1", user_id="R001"),
        now=NOW,
    )
    assert res == {"type": "forget_criterion", "field": expected_field}


def test_fp5_direct_slot_text_reply():
    sess = SessionState(
        session_id="s1",
        user_id="R001",
        pending_question={
            "field": "viewing_slot",
            "options": [
                {"label": "09:00", "quick_reply": {"kind": "select_slot", "value": "2026-12-19T09:00:00+07:00"}},
                {"label": "15:00", "quick_reply": {"kind": "select_slot", "value": "2026-12-19T15:00:00+07:00"}},
            ],
        },
    )
    r1 = try_fastpath(text_redacted="9h sáng", quick_reply=None, brief=_fresh_brief(), session=sess, now=NOW)
    assert r1 is not None and r1["payload"]["value"] == "2026-12-19T09:00:00+07:00"

    r2 = try_fastpath(text_redacted="3h chiều", quick_reply=None, brief=_fresh_brief(), session=sess, now=NOW)
    assert r2 is not None and r2["payload"]["value"] == "2026-12-19T15:00:00+07:00"

    # Unmatched time does NOT falsely trigger fastpath
    r3 = try_fastpath(text_redacted="11h trưa", quick_reply=None, brief=_fresh_brief(), session=sess, now=NOW)
    assert r3 is None


def test_fp6_direct_conflict_resolution_text():
    brief = _fresh_brief()
    apply_patch(brief, "budget_max_vnd", 12_000_000, source="user_msg")
    brief.conflicts = [
        BriefConflict(
            field="budget_max_vnd",
            confirmed_value=12_000_000,
            candidate_value=15_000_000,
            evidence="15 củ",
            created_at=NOW.isoformat(),
        )
    ]
    sess = SessionState(
        session_id="s1",
        user_id="R001",
        pending_question={"ambiguity_type": "conflict", "field": "budget_max_vnd", "options": []},
    )
    res = try_fastpath(text_redacted="15 củ", quick_reply=None, brief=brief, session=sess, now=NOW)
    assert res is not None
    assert res["type"] == "quick_reply"
    assert res["payload"]["kind"] == "resolve_conflict"
    assert res["payload"]["value"] == 15_000_000
