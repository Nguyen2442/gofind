from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.domain.security.masking import contains_unmasked_phone
from app.domain.services.property_insights import (
    compute_market_benchmark,
    compute_trust_passport,
    extract_cost_profile,
)
from app.infrastructure.clock import clock
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.persistence.db import db
from app.main import app


@pytest.fixture
def client(tmp_path):
    key_vault.clear_key()
    db.set_path(tmp_path / "insights_gofind.db")
    db.init_schema()
    with TestClient(app) as c:
        c.post("/api/admin/listings/seed")
        c.put("/api/admin/clock", json={"now_vn": "2026-12-16T14:00:00+07:00"})
        c.put("/api/admin/role", json={"role": "renter", "user_id": "R001"})
        yield c
    clock.set_override(None)


def test_cost_profile_parses_state_vs_commercial_rates_and_fees():
    commercial = extract_cost_profile(
        {
            "price_vnd": 10_000_000,
            "size_m2": 60,
            "description": "Điện 4.000đ/kWh, nước 100.000đ/người, phí quản lý 12.000đ/m², gửi xe máy 120k, cọc 2 tháng.",
        }
    )
    assert commercial["electricity_rate_kwh"] == 4_000
    assert commercial["electricity_is_state_rate"] is False
    assert commercial["water_rate"] == 100_000
    assert commercial["management_fee_vnd"] == 720_000
    assert commercial["moto_parking_vnd"] == 120_000
    assert commercial["deposit_months"] == 2.0
    assert commercial["estimated_total_vnd"] > 10_000_000
    assert commercial["move_in_cash_vnd"] == 30_000_000

    state_rate = extract_cost_profile(
        {
            "price_vnd": 9_000_000,
            "size_m2": 50,
            "description": "Bao phí quản lý, điện nước giá nhà nước, gửi xe máy miễn phí, cọc 1 tháng.",
        }
    )
    assert state_rate["electricity_is_state_rate"] is True
    assert state_rate["electricity_rate_kwh"] == 2_700
    assert state_rate["management_fee_vnd"] == 0
    assert state_rate["moto_parking_vnd"] == 0
    assert state_rate["move_in_cash_vnd"] == 18_000_000


def test_market_benchmark_flags_suspiciously_cheap_bait_listing():
    peers = [
        {"id": f"P{i}", "area": "Quận 1", "bedrooms": 2, "price_vnd": 18_000_000, "size_m2": 65}
        for i in range(5)
    ]
    bait = {
        "id": "BAIT",
        "area": "Quận 1",
        "bedrooms": 2,
        "price_vnd": 6_000_000,
        "size_m2": 65,
        "address_hint": "",
        "description": "Giá siêu rẻ bất ngờ",
        "stale_price": True,
        "injection_suspected": False,
        "duplicate_count": 0,
    }
    mkt = compute_market_benchmark(bait, peers + [bait])
    assert mkt["level"] == "warn"
    assert mkt["diff_vs_median_pct"] <= -35
    cost = extract_cost_profile(bait)
    trust = compute_trust_passport(bait, mkt, cost)
    assert trust["tier"] == "low"
    assert trust["score"] < 65


def test_insights_endpoint_is_zero_token_and_enforces_phone_masking(client: TestClient):
    before_calls = client.get("/api/logs/calls").json()["calls"]
    r = client.get("/api/listings/L001/insights")
    assert r.status_code == 200
    data = r.json()
    assert data["listing"]["id"] == "L001"
    assert data["cost_profile"]["estimated_total_vnd"] >= data["listing"]["price_vnd"]
    assert data["market_benchmark"]["peer_count"] >= 3
    assert 10 <= data["trust_passport"]["score"] <= 100
    assert len(data["nearest_places"]) == 3
    # Zero phone leaks for renter!
    assert not contains_unmasked_phone(json.dumps(data, ensure_ascii=False))
    # Zero LLM tokens consumed!
    after_calls = client.get("/api/logs/calls").json()["calls"]
    assert len(after_calls) == len(before_calls)


def test_compare_endpoint_returns_winners_verdicts_and_masks_phones(client: TestClient):
    # Invalid (< 2 unique listings) -> 422
    bad = client.post("/api/listings/compare", json={"listing_ids": ["L001", "L001"]})
    assert bad.status_code == 422

    r = client.post("/api/listings/compare", json={"listing_ids": ["L001", "L002", "L024"]})
    assert r.status_code == 200
    d = r.json()
    assert len(d["items"]) == 3
    assert d["best"]["lowest_rent"] in ("L001", "L002", "L024")
    assert d["best"]["lowest_total_cost"] in ("L001", "L002", "L024")
    assert d["best"]["largest_size"] in ("L001", "L002", "L024")
    assert len(d["verdicts"]) >= 2
    assert not contains_unmasked_phone(json.dumps(d, ensure_ascii=False))


def test_quick_book_from_drawer_strictly_requires_t2_confirmation(client: TestClient):
    ins = client.get("/api/listings/L001/insights").json()
    slot = ins["available_slots"][0]

    # Step 1: Propose quick-book -> creates pending T2 cards ONLY, 0 bookings yet!
    r_prop = client.post("/api/listings/L001/quick-book", json={"slot": slot})
    assert r_prop.status_code == 200
    cards = r_prop.json()["pending_actions"]
    assert len(cards) == 2
    assert len(client.get("/api/audit").json()["bookings"]) == 0

    # Step 2: Explicitly confirm book_viewing card -> booking created + audited!
    book_card = next(c for c in cards if c["action_type"] == "book_viewing")
    r_conf = client.post(
        f"/api/actions/{book_card['action_id']}/confirm",
        json={
            "confirmation_token": book_card["confirmation_token"],
            "params_hash": book_card["params_hash"],
        },
    )
    assert r_conf.status_code == 200
    audit = client.get("/api/audit").json()
    assert len(audit["bookings"]) == 1
    assert audit["bookings"][0]["listing_id"] == "L001"
