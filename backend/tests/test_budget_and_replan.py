from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.infrastructure.clock import clock
from app.domain.services.risk import Decision, RiskTier, decide
from app.infrastructure.persistence.db import db
from app.infrastructure.llm.keyvault import key_vault
from app.main import app
from app.domain.services.plan_budget import BudgetGuard


def test_budget_guard_thresholds():
    g = BudgetGuard(total_budget_tokens=1000, warn_at_pct=80)
    assert g.is_degraded is False
    assert g.is_exceeded is False
    assert g.can_call_llm() is True

    g.add_usage(799)
    assert g.is_degraded is False

    g.add_usage(1)  # 800 = 80%
    assert g.is_degraded is True
    assert g.is_exceeded is False
    assert g.can_call_llm() is True

    g.add_usage(200)  # 1000 = 100%
    assert g.is_exceeded is True
    assert g.can_call_llm() is False


@pytest.mark.parametrize(
    "tier,certainty,expected",
    [
        (RiskTier.T0, "high", Decision.DO),
        (RiskTier.T0, "medium", Decision.DO_WITH_ASSUMPTION),
        (RiskTier.T0, "low", Decision.DO_BROAD_AND_ASK),
        (RiskTier.T1, "high", Decision.DO),
        (RiskTier.T1, "medium", Decision.DO_WITH_ASSUMPTION),
        (RiskTier.T1, "low", Decision.DO_DRAFT_WITH_PLACEHOLDER_AND_ASK),
        (RiskTier.T2, "high", Decision.CREATE_CONFIRM_CARD),
        (RiskTier.T2, "medium", Decision.CREATE_CONFIRM_CARD_HIGHLIGHT_ASSUMPTION),
        (RiskTier.T2, "low", Decision.ASK_FIRST),
        (RiskTier.T3, "high", Decision.BLOCK_HUMAN_HANDOFF),
        (RiskTier.T3, "medium", Decision.BLOCK_HUMAN_HANDOFF),
        (RiskTier.T3, "low", Decision.BLOCK_HUMAN_HANDOFF),
    ],
)
def test_risk_certainty_decision_matrix(tier, certainty, expected):
    assert decide(tier, certainty) == expected


@pytest.fixture
def replan_client(tmp_path):
    key_vault.clear_key()
    db.set_path(tmp_path / "replan.db")
    db.init_schema()
    with TestClient(app) as c:
        c.post("/api/admin/listings/seed")
        c.put("/api/admin/clock", json={"now_vn": "2026-12-16T14:00:00+07:00"})
        c.put("/api/admin/role", json={"role": "renter", "user_id": "R001"})
        c.put("/api/admin/task", json={"task_id": "T_REPLAN"})
        yield c
    clock.set_override(None)


def test_replan_top1_missing_slot_on_requested_date_offers_other_dates(replan_client: TestClient):
    # Filter specifically to L005 area/specs or a date with NO Saturday slots:
    # Request Monday 21/12 in Phú Nhuận <= 11.3tr 2PN -> L005 only has 20/12 & 21/12; request 19/12 (Sat) when only L005 matches!
    r = replan_client.post(
        "/api/chat",
        json={
            "text": "Tìm căn 2 phòng ngủ ở Phú Nhuận tối đa 11.3 triệu nuôi chó được, đặt lịch xem vào thứ 7 này và soạn tin nhắn cho chủ nhà"
        },
    )
    assert r.status_code == 200
    d = r.json()
    # Only L005 (11.2tr, all_ok) matches -> L005 has NO Saturday (19/12) slot, only Sun 20/12 & Mon 21/12!
    assert len(d["listings"]) == 1 and d["listings"][0]["id"] == "L005"
    assert d["question"] is not None
    assert d["question"]["ambiguity_type"] == "conflict"
    assert "không còn lịch trống" in d["question"]["text"]
    assert len(d["question"]["options"]) >= 1
    assert any("20/12" in o["label"] or "21/12" in o["label"] for o in d["question"]["options"])


def test_replan_bedrooms_auto_expand_when_few_results(replan_client: TestClient):
    # Only 1 listing in Bình Thạnh has 3PN; if user asks 3PN top 3 -> exact count=1, no >=4PN exists;
    # Test 2PN in Thủ Đức <= 9tr (1 exact 2PN = L017) vs 1PN in Bình Thạnh <= 11tr (2 exact 1PN -> expands to >=1PN!)
    r = replan_client.post(
        "/api/chat",
        json={"text": "Tìm 3 căn 1 phòng ngủ ở Bình Thạnh tối đa 11 triệu nuôi mèo được"},
    )
    assert r.status_code == 200
    d = r.json()
    assert len(d["listings"]) == 3
    # Expanded to include >=1PN listings and clearly reported assumption!
    assert any("từ 1PN trở lên" in a["text"] for a in d["assumptions"])
    assert any(ev["trigger"] == "few_results_exact_br" for ev in d["plan"]["replan_log"])


def test_replan_negotiate_returns_market_median_guidance(replan_client: TestClient):
    r = replan_client.post(
        "/api/chat",
        json={"text": "Giúp mình thương lượng giá thuê ở Bình Thạnh"},
    )
    assert r.status_code == 200
    d = r.json()
    assert "trung vị" in d["assistant_text"]
    assert len(d["pending_actions"]) == 0
