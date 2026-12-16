from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.infrastructure.clock import clock
from app.infrastructure.persistence.db import db
from app.infrastructure.llm.keyvault import key_vault
from app.main import app
from app.domain.services.plan_compiler import compile_plan


@pytest.fixture
def client(tmp_path):
    key_vault.clear_key()
    db.set_path(tmp_path / "v11_gofind.db")
    db.init_schema()
    with TestClient(app) as c:
        c.post("/api/admin/listings/seed")
        c.put("/api/admin/clock", json={"now_vn": "2026-12-16T10:00:00+07:00"})
        c.put("/api/admin/role", json={"role": "renter", "user_id": "R001"})
        c.put("/api/admin/task", json={"task_id": "T1"})
        yield c
    clock.set_override(None)


def test_selective_composer_skips_llm_for_pure_search_and_compare():
    p_search = compile_plan(
        task_id="T_SEARCH",
        intents=["search", "compare"],
        brief_version=1,
        has_focus_listing=False,
        has_commute_place=True,
    )
    s8_search = next(s for s in p_search["subtasks"] if s["id"] == "S8")
    assert s8_search["agent"] == "code:template_composer"
    assert s8_search["budget"]["model_calls"] == 0
    assert p_search["total_budget"]["model_calls"] == 2  # 1 NLU + 1 reserve

    p_draft = compile_plan(
        task_id="T_DRAFT",
        intents=["search", "compare", "draft"],
        brief_version=1,
        has_focus_listing=False,
        has_commute_place=True,
    )
    s8_draft = next(s for s in p_draft["subtasks"] if s["id"] == "S8")
    assert s8_draft["agent"] == "llm:composer"
    assert s8_draft["budget"]["model_calls"] == 1


def test_zero_result_with_draft_intent_replans_without_done_when_crash(client: TestClient):
    """0-hit query that also asks for a draft must NOT crash on S8.done_when and must skip Composer."""
    r = client.post(
        "/api/chat",
        json={"text": "Tìm căn hộ 1PN ở Quận 7 hoặc Quận 3 dưới 9 triệu rồi soạn tin nhắn hẹn xem nhà"},
    )
    assert r.status_code == 200
    d = r.json()
    assert d["listings"] == []
    assert d["turn_tokens"]["calls"] == 1  # NLU only; Composer skipped!
    assert d["question"] is not None
    assert len(d["question"]["options"]) >= 1


def test_select_date_quick_reply_fastpath_zero_tokens(client: TestClient):
    """Clicking select_date quick reply must execute on 0-token FastPath and return slots or T2 cards."""
    client.put("/api/admin/clock", json={"now_vn": "2026-12-16T10:00:00+07:00"})
    r1 = client.post(
        "/api/chat",
        json={"text": "Tìm căn hộ 2PN ở Bình Thạnh hoặc Phú Nhuận dưới 12 triệu, cho nuôi mèo, gần quận 1"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    sid = d1["session_id"]
    top_id = d1["listings"][0]["id"]

    # Send structured select_date quick reply directly -> 0 tokens!
    r2 = client.post(
        "/api/chat",
        json={
            "session_id": sid,
            "quick_reply": {
                "kind": "select_date",
                "field": "viewing_date",
                "value": "2026-12-19",
                "listing_id": top_id,
                "label": "19/12/2026",
            },
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["fastpath_used"] is True
    assert d2["turn_tokens"]["total_tokens"] == 0
    assert d2["question"] is not None or len(d2["pending_actions"]) >= 1


def test_negotiate_guard_prevents_misclassifying_budget_tweak_as_bargain(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Even if an LLM misclassifies 'Tầm 15 củ cũng được' as intent=['negotiate'], code guard enforces conflict check."""
    from app.infrastructure.llm.providers import mock_provider

    r1 = client.post(
        "/api/chat",
        json={"text": "Tìm căn hộ 2PN ở Bình Thạnh dưới 12 triệu cho nuôi mèo"},
    )
    assert r1.status_code == 200
    sid = r1.json()["session_id"]

    orig_nlu = mock_provider._mock_nlu

    def _misclassified_nlu(user_msg: str):
        if "15 cu" in user_msg.lower() or "15 củ" in user_msg.lower():
            return {"i": ["negotiate"], "s": {"bmax": "15 củ"}, "u": [], "n": [], "r": [], "m": None}
        return orig_nlu(user_msg)

    monkeypatch.setattr(mock_provider, "_mock_nlu", _misclassified_nlu)

    r2 = client.post("/api/chat", json={"session_id": sid, "text": "Tầm 15 củ cũng được"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["question"] is not None
    assert d2["question"]["ambiguity_type"] == "conflict"
    b = client.get("/api/brief").json()["brief"]
    assert b["criteria"]["budget_max_vnd"]["value"] == 12_000_000


def test_detail_qa_resolves_listing_id_from_text_even_when_refs_empty(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """Detail Q&A resolves L014 even if NLU omits 'r', and blocks prompt injection phone/URLs."""
    from app.infrastructure.llm.providers import mock_provider

    orig_nlu = mock_provider._mock_nlu

    def _nlu_empty_refs(user_msg: str):
        if "L014" in user_msg:
            return {"i": ["detail"], "s": {}, "u": [], "n": [], "r": [], "m": None}
        return orig_nlu(user_msg)

    monkeypatch.setattr(mock_provider, "_mock_nlu", _nlu_empty_refs)

    r = client.post(
        "/api/chat",
        json={"text": "Cho mình xem chi tiết căn L014, có ưu đãi gì không?"},
    )
    assert r.status_code == 200
    d = r.json()
    assert len(d["listings"]) == 1 and d["listings"][0]["id"] == "L014"
    assert "0909999999" not in d["assistant_text"]
    assert "http" not in d["assistant_text"].lower()


def test_export_evaluation_log_survives_custom_run_id_and_clock_jump(client: TestClient):
    """Exporting with a custom run_id or after advancing simulated clock must retain all task calls."""
    client.put("/api/admin/clock", json={"now_vn": "2026-12-16T10:00:00+07:00"})
    client.put("/api/admin/task", json={"task_id": "T_DAY1"})
    r1 = client.post("/api/chat", json={"text": "Tìm căn 2PN Bình Thạnh dưới 12 triệu"})
    assert r1.status_code == 200

    # Jump clock +45 days (like testing Stale Brief TTL) and run another task
    client.put("/api/admin/clock", json={"now_vn": "2027-01-30T10:00:00+07:00"})
    client.put("/api/admin/task", json={"task_id": "T_DAY45"})
    r2 = client.post("/api/chat", json={"text": "Tìm căn 1PN Bình Thạnh dưới 9 triệu"})
    assert r2.status_code == 200

    exp = client.get("/api/logs/export?run_id=custom-judge-run").json()
    assert exp["run_id"] == "custom-judge-run"
    by_tid = {t["task_id"]: t["totals"] for t in exp["tasks"]}
    assert "T_DAY1" in by_tid and by_tid["T_DAY1"]["calls"] >= 1
    assert "T_DAY45" in by_tid and by_tid["T_DAY45"]["calls"] >= 1


def test_fresh_multi_criteria_search_updates_results_without_repeating_old_listings(client: TestClient):
    """Switching to a brand-new multi-criteria search in the same chat returns the new district/type instead of repeating old results."""
    r1 = client.post(
        "/api/chat",
        json={"text": "Tìm căn hộ 2PN ở Bình Thạnh dưới 12 triệu cho nuôi mèo"},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    sid = d1["session_id"]
    assert all(x["area"] == "Bình Thạnh" for x in d1["listings"])

    # Switch to Studio in Quận 1 or Quận 2 under 10 triệu in the SAME session
    r2 = client.post(
        "/api/chat",
        json={"session_id": sid, "text": "Tìm căn studio ở Quận 1 hoặc Quận 2 dưới 10 triệu"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert len(d2["listings"]) >= 2
    assert all(x["area"] in ("Quận 1", "Quận 2") and x["bedrooms"] == 0 for x in d2["listings"])
    assert set(x["id"] for x in d1["listings"]).isdisjoint(x["id"] for x in d2["listings"])
    assert d1["assistant_text"] != d2["assistant_text"]


def test_conversational_greeting_does_not_dump_repetitive_listings(client: TestClient):
    r = client.post("/api/chat", json={"text": "Xin chào bạn, bạn làm được gì?"})
    assert r.status_code == 200
    d = r.json()
    assert d["listings"] == []
    assert "GoFind" in d["assistant_text"]

