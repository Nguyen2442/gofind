from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.domain.security.masking import contains_unmasked_phone
from app.infrastructure.clock import clock
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.persistence.db import db
from app.main import app


@pytest.fixture
def client(tmp_path):
    key_vault.clear_key()
    db.set_path(tmp_path / "history_gofind.db")
    db.init_schema()
    with TestClient(app) as c:
        c.post("/api/admin/listings/seed")
        c.put("/api/admin/clock", json={"now_vn": "2026-12-16T14:00:00+07:00"})
        c.put("/api/admin/role", json={"role": "renter", "user_id": "R001"})
        c.put("/api/admin/task", json={"task_id": "TH1"})
        yield c
    clock.set_override(None)


def test_all_six_history_scenarios_load_and_preserve_masking(client: TestClient):
    sc_res = client.get("/api/history/scenarios")
    assert sc_res.status_code == 200
    scenarios = sc_res.json()["scenarios"]
    assert len(scenarios) == 6

    for sc in scenarios:
        load_res = client.post(f"/api/history/scenarios/{sc['id']}/load")
        assert load_res.status_code == 200
        loaded = load_res.json()
        assert loaded["active_user_id"] == sc["target_user_id"]
        assert loaded["new_session_id"]

        ov = client.get("/api/history/overview").json()
        assert ov["user_id"] == sc["target_user_id"]
        # Hard invariant: zero unmasked phone numbers in history overview or session transcripts!
        assert not contains_unmasked_phone(json.dumps(ov, ensure_ascii=False))
        for sess in ov["sessions"]:
            s_det = client.get(f"/api/history/sessions/{sess['session_id']}").json()
            assert not contains_unmasked_phone(json.dumps(s_det, ensure_ascii=False))


def test_returning_renter_unseen_filtering_and_zero_token_recall(client: TestClient):
    loaded = client.post("/api/history/scenarios/returning_active_renter/load").json()
    sid = loaded["new_session_id"]
    ov_before = client.get("/api/history/overview").json()
    seen_before = set(ov_before["memory"]["seen_listing_ids"])
    assert len(seen_before) >= 2
    assert ov_before["stats"]["bookings_count"] == 1
    assert ov_before["stats"]["outbox_count"] == 1
    assert ov_before["stats"]["contacted_count"] >= 1

    # 1. "Có căn nào mới không?" -> 0 tokens, MUST NOT repeat already-seen listings!
    r_new = client.post("/api/chat", json={"session_id": sid, "text": "Có căn nào mới không?"}).json()
    assert r_new["fastpath_used"] is True
    assert r_new["turn_tokens"]["total_tokens"] == 0
    returned_ids = {x["id"] for x in r_new["listings"]}
    assert len(returned_ids) >= 1
    assert returned_ids.isdisjoint(seen_before)

    # 2. "Bạn đang nhớ gì về tôi?" -> 0 tokens!
    r_mem = client.post("/api/chat", json={"session_id": sid, "text": "Bạn đang nhớ gì về tôi?"}).json()
    assert r_mem["fastpath_used"] is True
    assert r_mem["turn_tokens"]["total_tokens"] == 0
    assert "Nhu cầu tìm nhà" in r_mem["assistant_text"]

    # 3. "Tôi đã xem những căn nào rồi?" -> 0 tokens, returns masked seen cards!
    r_seen = client.post("/api/chat", json={"session_id": sid, "text": "Tôi đã xem những căn nào rồi?"}).json()
    assert r_seen["fastpath_used"] is True
    assert r_seen["turn_tokens"]["total_tokens"] == 0
    assert len(r_seen["listings"]) >= 2
    assert not contains_unmasked_phone(json.dumps(r_seen, ensure_ascii=False))

    # 4. "Shortlist của tôi" -> 0 tokens!
    r_short = client.post("/api/chat", json={"session_id": sid, "text": "Shortlist của tôi"}).json()
    assert r_short["fastpath_used"] is True
    assert r_short["turn_tokens"]["total_tokens"] == 0
    assert len(r_short["listings"]) >= 1

    # 5. "Lịch hẹn của tôi" -> 0 tokens!
    r_act = client.post("/api/chat", json={"session_id": sid, "text": "Lịch hẹn của tôi"}).json()
    assert r_act["fastpath_used"] is True
    assert r_act["turn_tokens"]["total_tokens"] == 0
    assert "lịch xem nhà" in r_act["assistant_text"].lower()


def test_time_travel_ttl_staleness_and_zero_token_reconfirm(client: TestClient):
    # Establish confirmed brief on R001
    client.post(
        "/api/chat",
        json={"text": "Tìm căn 2 phòng ngủ ở Quận 7 tối đa 14 triệu"},
    )
    # Shift clock +35 days (exceeds 30-day Brief TTL) & open New Session
    shift_res = client.post("/api/admin/clock/shift", json={"days": 35})
    assert shift_res.status_code == 200
    ns_res = client.post("/api/admin/session/new").json()
    assert len(ns_res["staled_fields"]) >= 2
    sid = ns_res["session_id"]

    # "Có căn nào mới không?" surfaces stale assumption chip + confirm_all_stale option
    r_new = client.post("/api/chat", json={"session_id": sid, "text": "Có căn nào mới không?"}).json()
    assert r_new["fastpath_used"] is True
    assert any(a["id"] == "asm_stale_brief" for a in r_new["assumptions"])

    # Confirm all stale criteria in 1 click at 0 tokens!
    r_conf = client.post(
        "/api/chat",
        json={"session_id": sid, "quick_reply": {"kind": "confirm_all_stale", "label": "Giữ & chốt lại"}},
    ).json()
    assert r_conf["fastpath_used"] is True
    assert r_conf["turn_tokens"]["total_tokens"] == 0

    ov = client.get("/api/history/overview").json()
    assert ov["stats"]["stale_count"] == 0
    assert ov["stats"]["confirmed_count"] >= 2


def test_multi_user_isolation_and_shortlist_seen_controls(client: TestClient):
    client.post("/api/history/scenarios/multi_user_isolation/load")

    ov_r1 = client.get("/api/history/overview?user_id=R001").json()
    ov_r2 = client.get("/api/history/overview?user_id=R002").json()
    assert ov_r1["memory"]["compact"] != ov_r2["memory"]["compact"]
    assert set(ov_r1["memory"]["shortlist"]).isdisjoint(set(ov_r2["memory"]["shortlist"]))

    # Toggle shortlist & clear seen on R001 does NOT affect R002
    target_lid = ov_r1["memory"]["seen_listing_ids"][0]
    t_res = client.post(f"/api/history/shortlist/{target_lid}").json()
    assert "shortlist" in t_res
    c_res = client.delete("/api/history/seen").json()
    assert c_res["seen_count"] == 0

    ov_r2_after = client.get("/api/history/overview?user_id=R002").json()
    assert ov_r2_after["stats"]["seen_count"] == ov_r2["stats"]["seen_count"]


def test_pii_redaction_in_history_and_address_detail_qa(client: TestClient):
    loaded = client.post("/api/history/scenarios/pii_redaction_history/load").json()
    s_det = client.get(f"/api/history/sessions/{loaded['new_session_id']}").json()
    dump_s = json.dumps(s_det, ensure_ascii=False)
    assert "0987654321" not in dump_s
    assert "demo.renter@example.com" not in dump_s
    assert "079200012345" not in dump_s
    assert "[SĐT_ĐÃ_ẨN]" in dump_s
    assert "[EMAIL_ĐÃ_ẨN]" in dump_s

    # Ask address & utility fee details about a rich listing -> includes street address_hint!
    r_det = client.post(
        "/api/chat",
        json={"text": "Cho mình hỏi địa chỉ cụ thể và chi phí điện nước căn L080"},
    ).json()
    l080 = client.get("/api/listings/L080").json()
    assert l080["address_hint"] != ""
    assert len(r_det["listings"]) == 1 and r_det["listings"][0]["id"] == "L080"
    assert not contains_unmasked_phone(json.dumps(r_det, ensure_ascii=False))
