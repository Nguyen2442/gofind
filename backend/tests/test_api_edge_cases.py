from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config
from app.infrastructure.clock import clock
from app.infrastructure.persistence.db import db
from app.infrastructure.llm.keyvault import key_vault
from app.main import app


@pytest.fixture
def api_client(tmp_path: Path):
    key_vault.clear_key()
    db.set_path(tmp_path / "api_edge.db")
    db.init_schema()
    with TestClient(app) as c:
        c.post("/api/admin/listings/seed")
        c.put("/api/admin/clock", json={"now_vn": "2026-12-16T14:00:00+07:00"})
        c.put("/api/admin/role", json={"role": "renter", "user_id": "R001"})
        yield c
    clock.set_override(None)
    key_vault.clear_key()


def test_admin_import_append_vs_replace_and_validation(api_client: TestClient):
    # Invalid payload -> 422
    bad = api_client.post("/api/admin/listings?mode=append", json={"listings": [{"id": "BAD"}]})
    assert bad.status_code == 422

    # Append 1 brand-new listing -> total increases from 220 to 221
    extra = {
        "places": [],
        "listings": [
            {
                "id": "L999",
                "title": "Căn hộ mới append Quận 2",
                "area": "Quận 2",
                "address_hint": "Thảo Điền",
                "lat": 10.805,
                "lng": 106.735,
                "price_vnd": 11000000,
                "price_updated_at": "2026-12-16",
                "bedrooms": 2,
                "size_m2": 65,
                "pet_policy": "cat_ok",
                "description": "Mới đăng, liên hệ 0905 111 999",
                "contact": {"owner_id": "U999", "name": "Anh Mới", "phone": "0905111999"},
                "viewing_slots": ["2026-12-19T10:00:00+07:00"],
                "posted_at": "2026-12-16T16:00:00+07:00",
                "status": "active",
            }
        ],
    }
    r_app = api_client.post("/api/admin/listings?mode=append", json=extra)
    assert r_app.status_code == 200
    assert r_app.json()["total_listings"] == 221

    # Phone masked for renter on appended listing!
    l999 = api_client.get("/api/listings/L999").json()
    assert l999["contact"]["phone"] == "090****999"
    assert "0905 111 999" not in l999["description"]

    # Replace mode replaces entire listings table with 1 item
    r_rep = api_client.post("/api/admin/listings?mode=replace", json=extra)
    assert r_rep.status_code == 200
    assert r_rep.json()["total_listings"] == 1


def test_clock_override_affects_stale_price_and_brief_ttl(api_client: TestClient):
    # Invalid clock -> 422
    assert api_client.put("/api/admin/clock", json={"now_vn": "not-a-date"}).status_code == 422

    # Establish confirmed brief on 2026-12-16
    api_client.patch("/api/brief/criteria/areas", json={"value": ["Bình Thạnh"]})
    b1 = api_client.get("/api/brief").json()["brief"]
    assert b1["criteria"]["areas"]["status"] == "confirmed"

    # L001 updated 2026-12-05 -> fresh on 2026-12-16
    assert api_client.get("/api/listings/L001").json()["stale_price"] is False

    # Move clock forward 45 days to 2027-01-30
    api_client.put("/api/admin/clock", json={"now_vn": "2027-01-30T10:00:00+07:00"})
    assert api_client.get("/api/listings/L001").json()["stale_price"] is True

    # New Session marks confirmed criteria older than 30 days as stale!
    ns = api_client.post("/api/admin/session/new").json()
    assert "areas" in ns["staled_fields"]
    b2 = api_client.get("/api/brief").json()["brief"]
    assert b2["criteria"]["areas"]["status"] == "stale"

    # Confirming stale criterion promotes it back to confirmed
    c_res = api_client.post("/api/brief/criteria/areas/confirm").json()
    assert c_res["confirmed"] is True
    assert c_res["brief"]["criteria"]["areas"]["status"] == "confirmed"


def test_brief_crud_and_error_codes(api_client: TestClient):
    assert api_client.patch("/api/brief/criteria/nonexistent", json={"value": 1}).status_code == 400
    assert api_client.delete("/api/brief/criteria/nonexistent").status_code == 400
    assert api_client.get("/api/listings/DOES_NOT_EXIST").status_code == 404
    assert api_client.get("/api/plans/DOES_NOT_EXIST").status_code == 404

    api_client.patch("/api/brief/criteria/budget_max_vnd", json={"value": 11_000_000})
    assert api_client.get("/api/brief").json()["brief"]["criteria"]["budget_max_vnd"]["value"] == 11_000_000

    api_client.delete("/api/brief/criteria/budget_max_vnd")
    assert api_client.get("/api/brief").json()["brief"]["criteria"]["budget_max_vnd"]["status"] == "missing"

    api_client.patch("/api/brief/criteria/areas", json={"value": ["Quận 7"]})
    api_client.delete("/api/brief")
    assert api_client.get("/api/brief").json()["compact"] == "empty"


def test_settings_byok_and_ollama_local_without_key(api_client: TestClient):
    # Default mock mode
    s0 = api_client.get("/api/settings/llm").json()
    assert s0["mode"] == "mock" and s0["has_key"] is False and len(s0["presets"]) == 8

    # Local Ollama endpoint works in live mode even without API key
    s_ol = api_client.put(
        "/api/settings/llm",
        json={"base_url": "http://host.docker.internal:11434/v1", "model": "qwen2.5:7b", "api_key": ""},
    ).json()
    assert s_ol["mode"] == "live" and s_ol["has_key"] is False

    # Remote provider WITH key -> live mode, masked key, never echoed
    secret = "AQ.Ab8RN6TESTKEY_NEVER_ECHO_1234567890"
    s_gem = api_client.put(
        "/api/settings/llm",
        json={
            "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
            "model": "gemini-3.5-flash-lite",
            "api_key": secret,
        },
    ).json()
    assert s_gem["mode"] == "live" and s_gem["has_key"] is True and s_gem["key_masked"] == "••••••••"
    assert secret not in json.dumps(s_gem)

    # Delete key -> back to mock
    s_del = api_client.delete("/api/settings/llm/key").json()
    assert s_del["mode"] == "mock" and s_del["has_key"] is False


def test_double_booking_same_slot_blocked_and_cancel_action(api_client: TestClient):
    from app.infrastructure.actions.gateway import action_gateway

    # Two distinct pending cards targeting the exact same (L001, 09:00) slot
    c1 = action_gateway.propose(
        action_type="book_viewing",
        params={"listing_id": "L001", "slot": "2026-12-19T09:00:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T_DBL",
    )
    c2 = action_gateway.propose(
        action_type="book_viewing",
        params={"listing_id": "L001", "slot": "2026-12-19T09:00:00+07:00", "renter_id": "R002"},
        session_id="s2",
        user_id="R002",
        task_id="T_DBL",
    )
    # First succeeds
    r1 = api_client.post(
        f"/api/actions/{c1['action_id']}/confirm",
        json={"confirmation_token": c1["confirmation_token"], "params_hash": c1["params_hash"]},
    )
    assert r1.status_code == 200
    # Second MUST be rejected (409 SLOT_UNAVAILABLE)
    r2 = api_client.post(
        f"/api/actions/{c2['action_id']}/confirm",
        json={"confirmation_token": c2["confirmation_token"], "params_hash": c2["params_hash"]},
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "SLOT_UNAVAILABLE"

    # Cancel action works and prevents subsequent confirm
    c3 = action_gateway.propose(
        action_type="book_viewing",
        params={"listing_id": "L001", "slot": "2026-12-19T15:00:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T_DBL",
    )
    rc = api_client.post(f"/api/actions/{c3['action_id']}/cancel")
    assert rc.status_code == 200 and rc.json()["status"] == "cancelled"
    r3 = api_client.post(
        f"/api/actions/{c3['action_id']}/confirm",
        json={"confirmation_token": c3["confirmation_token"], "params_hash": c3["params_hash"]},
    )
    assert r3.status_code == 410


def test_listing_becomes_inactive_before_confirm_rejected(api_client: TestClient):
    from app.infrastructure.actions.gateway import action_gateway

    card = action_gateway.propose(
        action_type="book_viewing",
        params={"listing_id": "L002", "slot": "2026-12-19T10:00:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T_INACT",
    )
    # Mark L002 inactive in DB before user confirms
    with db.transaction(immediate=True) as conn:
        conn.execute("UPDATE listings SET status = 'inactive' WHERE id = 'L002'")

    res = api_client.post(
        f"/api/actions/{card['action_id']}/confirm",
        json={"confirmation_token": card["confirmation_token"], "params_hash": card["params_hash"]},
    )
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "LISTING_INACTIVE"
