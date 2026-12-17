from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.domain.models.brief import SearchBrief
from app.domain.models.session import SessionState
from app.domain.services.fastpath import try_fastpath
from app.domain.services.rank import rank_listings
from app.infrastructure.clock import clock
from app.infrastructure.llm.gateway import LLMGateway
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.llm.meter import TokenMeter
from app.infrastructure.llm.providers import OpenAICompatProvider, ProviderResult
from app.infrastructure.persistence.db import db
from app.infrastructure.persistence.listing_repo import listing_repo
from app.main import app

VN = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 12, 16, 14, 0, tzinfo=VN)


@pytest.fixture
def client(tmp_path):
    key_vault.clear_key()
    db.set_path(tmp_path / "v13_opt.db")
    db.init_schema()
    with TestClient(app) as c:
        c.post("/api/admin/listings/seed")
        c.put("/api/admin/clock", json={"now_vn": "2026-12-16T10:00:00+07:00"})
        c.put("/api/admin/role", json={"role": "renter", "user_id": "R001"})
        c.put("/api/admin/task", json={"task_id": "T1"})
        yield c
    key_vault.clear_key()
    clock.set_override(None)


@pytest.mark.parametrize(
    "greeting",
    [
        "Xin chào bạn",
        "Hello GoFind",
        "Bạn làm được gì?",
        "Cảm ơn bạn nhiều nhé",
        "Thanks ạ",
    ],
)
def test_fp10_greetings_and_thanks_use_zero_tokens(client: TestClient, greeting: str):
    r = client.post("/api/chat", json={"text": greeting})
    assert r.status_code == 200
    d = r.json()
    assert d["fastpath_used"] is True
    assert d["turn_tokens"]["total_tokens"] == 0
    assert d["turn_tokens"]["calls"] == 0
    assert d["listings"] == []


def test_fp10_residual_guard_escalates_greeting_with_search_criteria(client: TestClient):
    """Greeting + actual rental request MUST NOT be swallowed by greeting FastPath."""
    r = client.post(
        "/api/chat",
        json={"text": "Xin chào bạn, tìm giúp mình căn 2PN ở Quận 7 dưới 14 triệu"},
    )
    assert r.status_code == 200
    d = r.json()
    assert d["fastpath_used"] is False
    assert len(d["listings"]) >= 1
    assert all(x["area"] == "Quận 7" for x in d["listings"])


def test_fp3_booking_prefix_and_fp3b_direct_id_selection_and_missing_id_guard(client: TestClient):
    r1 = client.post("/api/chat", json={"text": "Tìm căn 2PN ở Quận 7 dưới 14 triệu"})
    assert r1.status_code == 200
    d1 = r1.json()
    sid = d1["session_id"]
    second_id = d1["listings"][1]["id"]

    # "Đặt lịch xem căn thứ 2" -> 0 tokens!
    r2 = client.post("/api/chat", json={"session_id": sid, "text": "Đặt lịch xem căn thứ 2"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["fastpath_used"] is True
    assert d2["turn_tokens"]["total_tokens"] == 0
    assert d2["listings"][0]["id"] == second_id

    # "Đặt lịch căn L001" -> 0 tokens!
    r3 = client.post("/api/chat", json={"session_id": sid, "text": "Đặt lịch căn L001"})
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["fastpath_used"] is True
    assert d3["turn_tokens"]["total_tokens"] == 0
    assert d3["listings"][0]["id"] == "L001"

    # Nonexistent ID "Chọn căn L999" -> graceful message, NEVER crashes with NoneType!
    r4 = client.post("/api/chat", json={"session_id": sid, "text": "Chọn căn L999"})
    assert r4.status_code == 200
    d4 = r4.json()
    assert d4["fastpath_used"] is True
    assert d4["turn_tokens"]["total_tokens"] == 0
    assert d4["listings"] == []
    assert "L999" in d4["assistant_text"]


def test_fp6b_typed_pending_option_label_matches_at_zero_tokens():
    brief = SearchBrief(user_id="R001", updated_at=NOW.isoformat())
    brief.ensure_all_fields()
    sess = SessionState(
        session_id="s_opt",
        user_id="R001",
        pending_question={
            "field": "pets",
            "ambiguity_type": "missing_required",
            "options": [
                {
                    "label": "Bỏ yêu cầu nuôi chó (+6 căn)",
                    "quick_reply": {"kind": "relax_constraint", "field": "pets", "value": None},
                }
            ],
        },
    )
    fp = try_fastpath(
        text_redacted="bỏ yêu cầu nuôi chó",
        quick_reply=None,
        brief=brief,
        session=sess,
        now=NOW,
    )
    assert fp is not None
    assert fp["type"] == "quick_reply"
    assert fp["payload"]["kind"] == "relax_constraint"


def test_delete_and_refresh_quick_reply_updates_results_at_zero_tokens(client: TestClient):
    r1 = client.post(
        "/api/chat",
        json={"text": "Tìm căn 2PN ở Quận 7 dưới 13 triệu cho nuôi mèo"},
    )
    assert r1.status_code == 200
    sid = r1.json()["session_id"]

    # Clicking '×' on the 'Nuôi mèo' filter chip triggers 0-token delete_and_refresh
    r2 = client.post(
        "/api/chat",
        json={
            "session_id": sid,
            "quick_reply": {
                "kind": "delete_and_refresh",
                "field": "pets",
                "label": "Bỏ lọc Nuôi mèo",
            },
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["fastpath_used"] is True
    assert d2["turn_tokens"]["total_tokens"] == 0
    assert len(d2["listings"]) >= 1
    b = client.get("/api/brief").json()["brief"]
    assert b["criteria"]["pets"]["status"] == "missing"


def test_detail_qa_explicit_listing_id_overrides_previous_focus_listing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    """When focus_listing_id is L001, asking detail about L014 must answer about L014 even if NLU omits refs."""
    from app.infrastructure.llm.providers import mock_provider

    r1 = client.post("/api/chat", json={"text": "Đặt lịch căn L001"})
    assert r1.status_code == 200
    sid = r1.json()["session_id"]

    orig_nlu = mock_provider._mock_nlu

    def _nlu_no_refs(user_msg: str):
        if "L014" in user_msg:
            return {"i": ["detail"], "s": {}, "u": [], "n": [], "r": [], "m": None}
        return orig_nlu(user_msg)

    monkeypatch.setattr(mock_provider, "_mock_nlu", _nlu_no_refs)

    r2 = client.post(
        "/api/chat",
        json={"session_id": sid, "text": "Cho mình xem chi tiết căn L014 có ưu đãi gì không?"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert len(d2["listings"]) == 1
    assert d2["listings"][0]["id"] == "L014"


def test_llm_gateway_bounded_lru_cache_and_secondary_model_fallback(tmp_path):
    async def _run() -> None:
        db.set_path(tmp_path / "gw_test.db")
        db.init_schema()
        meter = TokenMeter(database=db)

        seen_overrides: list[str | None] = []

        class FakeLiveProvider(OpenAICompatProvider):
            async def chat_completion(self, *, messages, max_tokens, temperature=0.0, json_mode=True, model_override=None, timeout_sec=20.0):  # type: ignore[override]
                seen_overrides.append(model_override)
                if model_override == "broken-mini-model":
                    raise RuntimeError("model not found")
                return ProviderResult(
                    content='{"sum":"Tóm tắt nhanh","dr":null}',
                    model=model_override or "primary-pro-model",
                    provider_host="fake.local",
                    input_tokens=50,
                    cached_input_tokens=0,
                    output_tokens=15,
                    usage_source="provider",
                    latency_ms=5,
                    finish_reason="stop",
                )

        gw = LLMGateway(database=db, meter=meter, live_provider=FakeLiveProvider(), max_cache_entries=16)

        # 1. Configure secondary_model -> composer uses secondary_model
        key_vault.configure(
            base_url="https://api.openai.com/v1",
            model="primary-pro-model",
            secondary_model="fast-mini-model",
            api_key="sk-testdummykey1234567890",
        )
        res1 = await gw.call_json(
            agent="composer",
            purpose="compose",
            messages=[{"role": "user", "content": "msg-0"}],
            max_tokens=120,
        )
        assert res1["cache_hit"] is False
        assert seen_overrides[-1] == "fast-mini-model"

        # 2. Configure broken secondary_model -> seamlessly falls back to primary model!
        key_vault.configure(
            base_url="https://api.openai.com/v1",
            model="primary-pro-model",
            secondary_model="broken-mini-model",
            api_key="sk-testdummykey1234567890",
        )
        res2 = await gw.call_json(
            agent="composer",
            purpose="compose",
            messages=[{"role": "user", "content": "msg-fallback"}],
            max_tokens=120,
        )
        assert res2["data"]["sum"] == "Tóm tắt nhanh"
        assert seen_overrides[-2:] == ["broken-mini-model", None]

        # 3. Bounded LRU cache caps at max_cache_entries=16
        for idx in range(25):
            await gw.call_json(
                agent="nlu",
                purpose="understand",
                messages=[{"role": "user", "content": f"lru-entry-{idx}"}],
                max_tokens=80,
            )
        assert len(gw._cache) == 16
        key_vault.clear_key()

    asyncio.run(_run())


def test_list_market_peers_and_rank_injection_hygiene_penalty(client: TestClient):
    peers = listing_repo.list_market_peers()
    assert len(peers) >= 200
    assert set(peers[0].keys()) == {"id", "area", "bedrooms", "price_vnd", "size_m2"}

    base = {
        "area": "Quận 7",
        "price_vnd": 10_000_000,
        "size_m2": 55.0,
        "bedrooms": 2,
        "pet_policy": "cat_ok",
        "lat": 10.73,
        "lng": 106.72,
        "posted_at": "2026-12-15T10:00:00+07:00",
        "stale_price": False,
        "viewing_slots": ["2026-12-19T09:00:00+07:00"],
    }
    clean_item = {**base, "id": "L902", "title": "Clean Apartment", "injection_suspected": False}
    flagged_item = {**base, "id": "L901", "title": "Flagged Apartment", "injection_suspected": True}

    ranked = rank_listings([flagged_item, clean_item], top_k=2, now=NOW)
    assert ranked[0]["id"] == "L902"
    assert ranked[0]["score"] > ranked[1]["score"]
