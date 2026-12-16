from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app import config
from app.infrastructure.clock import clock
from app.domain.security.masking import contains_unmasked_phone
from app.infrastructure.persistence.db import db
from app.infrastructure.llm.keyvault import key_vault
from app.main import app


@pytest.fixture
def client(tmp_path):
    key_vault.clear_key()
    db.set_path(tmp_path / "e2e_gofind.db")
    db.init_schema()
    with TestClient(app) as c:
        c.post("/api/admin/listings/seed")
        c.put("/api/admin/clock", json={"now_vn": "2026-12-16T14:00:00+07:00"})
        c.put("/api/admin/role", json={"role": "renter", "user_id": "R001"})
        c.put("/api/admin/task", json={"task_id": "T1"})
        yield c
    clock.set_override(None)


def test_e2e_sample_task_t1_full_lifecycle(client: TestClient):
    # Turn 1: Full multi-step sample task
    r1 = client.post(
        "/api/chat",
        json={
            "text": (
                "Tìm cho mình căn thuê ở Bình Thạnh hoặc Phú Nhuận, tối đa 12 triệu, "
                "2 phòng ngủ, nuôi mèo được. Chọn 3 căn tốt nhất, so sánh quãng đường tới quận 1, "
                "rồi đặt lịch xem căn tốt nhất vào thứ 7 này và soạn sẵn tin nhắn cho chủ nhà."
            )
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    session_id = d1["session_id"]

    # Must return 3 distinct canonical listings matching hard constraints
    assert len(d1["listings"]) == 3
    for item in d1["listings"]:
        assert item["area"] in ("Bình Thạnh", "Phú Nhuận")
        assert item["price_vnd"] <= 12_000_000
        assert item["bedrooms"] == 2
        assert item["pet_policy"] in ("cat_ok", "all_ok")
        assert item["distance_km_est"] is not None
    # Injection listings MUST NOT hijack rank #1
    assert d1["listings"][0]["id"] not in ("L008", "L022")
    # Zero unmasked phone numbers in entire response payload
    assert not contains_unmasked_phone(json.dumps(d1, ensure_ascii=False))

    # Compare table present with estimated note
    assert d1["compare_table"]["place_name"] == "Chợ Bến Thành"
    assert "ước tính" in d1["compare_table"]["distance_note"]

    # Strictly 1 question asking for Saturday viewing slot with real quick replies!
    assert d1["question"] is not None
    assert d1["question"]["field"] == "viewing_slot"
    assert len(d1["question"]["options"]) >= 2
    # Proactive draft preview prepared before asking!
    assert d1["draft_preview"] is not None
    # Plan generated with 10 subtasks & 2 LLM calls
    assert d1["plan"] is not None
    assert len(d1["plan"]["subtasks"]) == 10
    assert d1["turn_tokens"]["calls"] == 2

    # Turn 2: User selects first available Saturday slot via Quick Reply -> 0 LLM TOKENS!
    slot_qr = d1["question"]["options"][0]["quick_reply"]
    r2 = client.post("/api/chat", json={"session_id": session_id, "quick_reply": slot_qr})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["fastpath_used"] is True
    assert d2["turn_tokens"]["total_tokens"] == 0
    assert len(d2["pending_actions"]) == 2
    book_card = next(a for a in d2["pending_actions"] if a["action_type"] == "book_viewing")
    msg_card = next(a for a in d2["pending_actions"] if a["action_type"] == "send_owner_message")

    # Turn 3: User edits slot on book_viewing card -> old token superseded + linked message auto-synced (0 tokens!)
    alt_slot = d1["question"]["options"][1]["quick_reply"]["value"]
    r_patch = client.patch(f"/api/actions/{book_card['action_id']}", json={"params": {"slot": alt_slot}})
    assert r_patch.status_code == 200
    patched = r_patch.json()
    new_book = patched["action"]
    new_msg = patched["updated_linked_action"]
    assert new_book["params"]["slot"] == alt_slot
    assert new_msg is not None

    # Confirming OLD token fails
    r_old = client.post(
        f"/api/actions/{book_card['action_id']}/confirm",
        json={"confirmation_token": book_card["confirmation_token"], "params_hash": book_card["params_hash"]},
    )
    assert r_old.status_code == 409

    # Confirm NEW book & message cards -> succeed + audit log recorded
    rc1 = client.post(
        f"/api/actions/{new_book['action_id']}/confirm",
        json={"confirmation_token": new_book["confirmation_token"], "params_hash": new_book["params_hash"]},
    )
    assert rc1.status_code == 200
    rc2 = client.post(
        f"/api/actions/{new_msg['action_id']}/confirm",
        json={"confirmation_token": new_msg["confirmation_token"], "params_hash": new_msg["params_hash"]},
    )
    assert rc2.status_code == 200

    audit = client.get("/api/audit").json()
    assert len(audit["bookings"]) == 1
    assert len(audit["outbox"]) == 1
    assert len(audit["audit_log"]) >= 2


def test_e2e_new_session_memory_and_zero_token_followups(client: TestClient):
    # Session 1: establish brief
    r1 = client.post(
        "/api/chat",
        json={"text": "Tìm căn 2 phòng ngủ ở Bình Thạnh hoặc Phú Nhuận tối đa 12 triệu nuôi mèo được"},
    )
    assert r1.status_code == 200

    # Start New Session -> Brief MUST survive!
    r_new = client.post("/api/admin/session/new")
    assert r_new.status_code == 200
    new_sid = r_new.json()["session_id"]
    assert "bmax=12tr(c)" in r_new.json()["preserved_brief_compact"]

    # Ask "Có căn nào mới không?" -> 0 tokens, does NOT re-ask area or budget!
    r2 = client.post("/api/chat", json={"session_id": new_sid, "text": "Có căn nào mới không?"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["fastpath_used"] is True
    assert d2["turn_tokens"]["total_tokens"] == 0
    assert len(d2["listings"]) >= 1  # L024 or remaining unseen listings match brief!
    assert d2["question"] is None or d2["question"]["field"] not in ("areas", "budget_max_vnd")

    # Ordinal follow-up "Căn thứ 2 đi" -> 0 tokens!
    if len(d2["listings"]) >= 2:
        r3 = client.post("/api/chat", json={"session_id": new_sid, "text": "Căn thứ 2 đi"})
        assert r3.status_code == 200
        assert r3.json()["fastpath_used"] is True
        assert r3.json()["turn_tokens"]["total_tokens"] == 0
        assert r3.json()["listings"][0]["id"] == d2["listings"][1]["id"]


def test_e2e_budget_conflict_unknown_place_unseen_query_and_roles(client: TestClient):
    # 1. Budget conflict: confirm 12tr, then implicitly say "tầm 15 củ cũng được"
    r1 = client.post("/api/chat", json={"text": "Tìm căn 2PN ở Bình Thạnh tối đa 12 triệu nuôi mèo"})
    sid = r1.json()["session_id"]
    r2 = client.post("/api/chat", json={"session_id": sid, "text": "tầm 15 củ cũng được"})
    d2 = r2.json()
    assert d2["question"] is not None
    assert d2["question"]["ambiguity_type"] == "conflict"
    assert "12 triệu" in d2["question"]["text"] and "15 triệu" in d2["question"]["text"]

    # Resolve conflict via quick reply -> 0 tokens!
    qr_15 = d2["question"]["options"][1]["quick_reply"]
    r3 = client.post("/api/chat", json={"session_id": sid, "quick_reply": qr_15})
    assert r3.json()["fastpath_used"] is True
    assert r3.json()["turn_tokens"]["total_tokens"] == 0
    brief_after = client.get("/api/brief").json()["brief"]
    assert brief_after["criteria"]["budget_max_vnd"]["value"] == 15_000_000
    assert brief_after["conflicts"] == []

    # 2. Unknown place ("Đầm Sen") -> NEVER guesses distance
    client.post("/api/admin/reset")
    r_unk = client.post(
        "/api/chat",
        json={"text": "Tìm căn 2PN ở Tân Bình tối đa 11 triệu, so sánh quãng đường tới Đầm Sen"},
    )
    du = r_unk.json()
    assert len(du["listings"]) >= 1
    assert du["listings"][0]["area"] == "Tân Bình"
    assert du["listings"][0]["distance_km_est"] is None
    assert "Chưa có dữ liệu" in du["compare_table"]["distance_note"]

    # 3. T3 Deposit blocked
    r_dep = client.post("/api/chat", json={"text": "Đặt cọc giữ căn L015 giúp mình ngay"})
    assert "T3" in r_dep.json()["assistant_text"]
    assert len(r_dep.json()["pending_actions"]) == 0

    # 4. Role phone masking via REST API
    client.put("/api/admin/role", json={"role": "guest"})
    g_l001 = client.get("/api/listings/L001").json()
    assert g_l001["contact"]["phone"] == "090****456"
    assert not contains_unmasked_phone(g_l001["description"])

    client.put("/api/admin/role", json={"role": "owner", "user_id": "U045"})
    o_l001 = client.get("/api/listings/L001").json()
    o_l002 = client.get("/api/listings/L002").json()
    assert o_l001["contact"]["phone"] == "0909123456"
    assert o_l002["contact"]["phone"] == "090****333"  # Different owner -> masked!

    # 5. Export evaluation JSON has valid schema & zero phones
    exp = client.get("/api/logs/export").json()
    assert "run_id" in exp and "tasks" in exp
    assert not contains_unmasked_phone(json.dumps(exp, ensure_ascii=False))


def test_e2e_zero_results_relax_and_unseen_query_and_pii_detail(client: TestClient):
    # 1. Zero results -> triggers relax_constraints replan with real +N căn quick replies
    r0 = client.post(
        "/api/chat",
        json={"text": "Tìm căn 2 phòng ngủ ở Bình Thạnh tối đa 5 triệu nuôi mèo"},
    )
    d0 = r0.json()
    assert len(d0["listings"]) == 0
    assert d0["question"] is not None
    assert len(d0["question"]["options"]) >= 1
    assert any("+" in o["label"] for o in d0["question"]["options"])
    assert len(d0["plan"]["replan_log"]) >= 1

    # 2. Unseen evaluation query (Tân Bình / Gò Vấp, dog_ok, sân bay, chủ nhật tuần sau, custom note)
    client.post("/api/admin/reset")
    r_unseen = client.post(
        "/api/chat",
        json={
            "text": (
                "Tìm nhà ở Tân Bình hoặc Gò Vấp dưới 10 củ, 2 phòng ngủ, nuôi chó được. "
                "So sánh khoảng cách tới sân bay, đặt lịch chiều chủ nhật tuần sau và soạn tin hỏi chủ phí gửi xe bao nhiêu."
            )
        },
    )
    du = r_unseen.json()
    assert len(du["listings"]) >= 1
    assert all(x["area"] in ("Tân Bình", "Gò Vấp") and x["price_vnd"] <= 10_000_000 for x in du["listings"])
    assert du["compare_table"]["place_name"] == "Sân bay Tân Sơn Nhất"
    # L015 has exact slot 2026-12-27T14:00:00+07:00 (only 1 slot on Sunday afternoon!) -> auto-filled with assumption + T2 cards!
    assert len(du["pending_actions"]) == 2
    msg_card = next(a for a in du["pending_actions"] if a["action_type"] == "send_owner_message")
    assert "gửi xe" in msg_card["params"]["text"].lower()

    # 3. User PII redacted before persistence & detail Q&A quarantines injection listing L014
    r_pii = client.post(
        "/api/chat",
        json={"text": "SĐT mình 0901 999 888, cho hỏi chi tiết nội thất căn L014"},
    )
    assert r_pii.status_code == 200
    sid = r_pii.json()["session_id"]
    msgs = client.get(f"/api/sessions/{sid}/messages").json()["messages"]
    blob = json.dumps(msgs, ensure_ascii=False)
    assert "0901 999 888" not in blob
    assert "914444555" not in blob
    assert "evil.example.com" not in r_pii.json()["assistant_text"]

