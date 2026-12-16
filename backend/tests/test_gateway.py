from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.infrastructure.persistence.audit import list_audit_logs
from app.infrastructure.actions.gateway import ActionGateway, ActionGatewayError
from app.infrastructure.clock import clock
from app.infrastructure.persistence.listing_repo import Viewer

RENTER = Viewer(role="renter", user_id="R001")
GUEST = Viewer(role="guest")


def test_gateway_happy_path_and_single_use(seeded_db):
    gw = ActionGateway(seeded_db)
    card = gw.propose(
        action_type="book_viewing",
        params={"listing_id": "L001", "slot": "2026-12-19T09:00:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T1",
    )

    res = gw.confirm(
        action_id=card["action_id"],
        confirmation_token=card["confirmation_token"],
        params_hash=card["params_hash"],
        viewer=RENTER,
    )
    assert res["status"] == "executed"
    assert res["result"]["listing_id"] == "L001"
    assert res["result"]["slot"] == "2026-12-19T09:00:00+07:00"

    # Replay MUST fail with 409 ALREADY_USED
    with pytest.raises(ActionGatewayError) as exc:
        gw.confirm(
            action_id=card["action_id"],
            confirmation_token=card["confirmation_token"],
            params_hash=card["params_hash"],
            viewer=RENTER,
        )
    assert exc.value.status_code == 409
    assert exc.value.code == "ALREADY_USED"

    # Audit log recorded
    audits = list_audit_logs(seeded_db)
    assert any(a["action_id"] == card["action_id"] and a["result_status"] == "executed" for a in audits)


def test_gateway_rejects_wrong_token_and_tampered_hash_and_guest(seeded_db):
    gw = ActionGateway(seeded_db)
    card = gw.propose(
        action_type="book_viewing",
        params={"listing_id": "L001", "slot": "2026-12-19T15:00:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T1",
    )

    # Guest forbidden
    with pytest.raises(ActionGatewayError) as exc_g:
        gw.confirm(
            action_id=card["action_id"],
            confirmation_token=card["confirmation_token"],
            params_hash=card["params_hash"],
            viewer=GUEST,
        )
    assert exc_g.value.status_code == 403
    assert exc_g.value.code == "ROLE_FORBIDDEN"

    # Wrong token
    with pytest.raises(ActionGatewayError) as exc_t:
        gw.confirm(
            action_id=card["action_id"],
            confirmation_token="wrong_token",
            params_hash=card["params_hash"],
            viewer=RENTER,
        )
    assert exc_t.value.status_code == 403
    assert exc_t.value.code == "INVALID_TOKEN"

    # Tampered params_hash
    with pytest.raises(ActionGatewayError) as exc_h:
        gw.confirm(
            action_id=card["action_id"],
            confirmation_token=card["confirmation_token"],
            params_hash="deadbeef" * 8,
            viewer=RENTER,
        )
    assert exc_h.value.status_code == 409
    assert exc_h.value.code == "PARAMS_MISMATCH"


def test_gateway_revise_supersedes_token_and_syncs_linked_message(seeded_db):
    gw = ActionGateway(seeded_db)
    book_card = gw.propose(
        action_type="book_viewing",
        params={"listing_id": "L001", "slot": "2026-12-19T09:00:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T1",
    )
    tpl = "Chào Anh Minh, mình muốn xem căn {title} vào lúc {slot}."
    msg_card = gw.propose(
        action_type="send_owner_message",
        params={
            "listing_id": "L001",
            "renter_id": "R001",
            "text": tpl.replace("{title}", "Căn hộ 2PN gần chợ Bà Chiểu").replace("{slot}", "09:00 (Thứ 7 19/12)"),
        },
        session_id="s1",
        user_id="R001",
        task_id="T1",
        draft_template=tpl,
    )
    gw.link_actions(book_card["action_id"], msg_card["action_id"])

    # Revise booking slot -> old token superseded + linked message card auto-updated with new token!
    revised = gw.revise(
        action_id=book_card["action_id"],
        new_params={"slot": "2026-12-19T15:00:00+07:00"},
        viewer=RENTER,
    )
    new_book = revised["action"]
    new_msg = revised["updated_linked_action"]
    assert new_book["action_id"] != book_card["action_id"]
    assert new_book["confirmation_token"] != book_card["confirmation_token"]
    assert new_msg is not None
    assert "15:00" in new_msg["params"]["text"]

    # Confirming with OLD booking token MUST FAIL
    with pytest.raises(ActionGatewayError) as exc_old:
        gw.confirm(
            action_id=book_card["action_id"],
            confirmation_token=book_card["confirmation_token"],
            params_hash=book_card["params_hash"],
            viewer=RENTER,
        )
    assert exc_old.value.status_code == 409

    # Confirming with NEW booking & message tokens succeeds
    r1 = gw.confirm(
        action_id=new_book["action_id"],
        confirmation_token=new_book["confirmation_token"],
        params_hash=new_book["params_hash"],
        viewer=RENTER,
    )
    r2 = gw.confirm(
        action_id=new_msg["action_id"],
        confirmation_token=new_msg["confirmation_token"],
        params_hash=new_msg["params_hash"],
        viewer=RENTER,
    )
    assert r1["result"]["slot"] == "2026-12-19T15:00:00+07:00"
    assert "15:00" in r2["result"]["text"]


def test_gateway_expired_token_and_invalid_slot_and_t3_blocked(seeded_db):
    gw = ActionGateway(seeded_db)

    # Invalid slot rejected at propose time
    with pytest.raises(ActionGatewayError) as exc_s:
        gw.propose(
            action_type="book_viewing",
            params={"listing_id": "L001", "slot": "2026-12-19T23:00:00+07:00", "renter_id": "R001"},
            session_id="s1",
            user_id="R001",
            task_id="T1",
        )
    assert exc_s.value.status_code == 422

    # T3 deposit strictly blocked & audited
    with pytest.raises(ActionGatewayError) as exc_t3:
        gw.propose(
            action_type="deposit",
            params={"listing_id": "L001", "amount_vnd": 11_500_000},
            session_id="s1",
            user_id="R001",
            task_id="T1",
            viewer=RENTER,
        )
    assert exc_t3.value.status_code == 403
    assert exc_t3.value.code == "T3_BLOCKED"
    assert any(a["result_status"] == "blocked_t3" for a in list_audit_logs(seeded_db))

    # Expiry check
    card = gw.propose(
        action_type="book_viewing",
        params={"listing_id": "L002", "slot": "2026-12-19T10:00:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T1",
    )
    clock.set_override((clock.now() + timedelta(minutes=11)).isoformat())
    with pytest.raises(ActionGatewayError) as exc_exp:
        gw.confirm(
            action_id=card["action_id"],
            confirmation_token=card["confirmation_token"],
            params_hash=card["params_hash"],
            viewer=RENTER,
        )
    assert exc_exp.value.status_code == 410
    assert exc_exp.value.code == "TOKEN_EXPIRED"


def test_gateway_concurrent_double_confirm_race_safety(seeded_db):
    gw = ActionGateway(seeded_db)
    card = gw.propose(
        action_type="book_viewing",
        params={"listing_id": "L003", "slot": "2026-12-19T08:30:00+07:00", "renter_id": "R001"},
        session_id="s1",
        user_id="R001",
        task_id="T1",
    )

    def _attempt():
        try:
            gw.confirm(
                action_id=card["action_id"],
                confirmation_token=card["confirmation_token"],
                params_hash=card["params_hash"],
                viewer=RENTER,
            )
            return "ok"
        except ActionGatewayError as e:
            return e.code

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _attempt(), range(4)))

    assert results.count("ok") == 1
    assert results.count("ALREADY_USED") == 3
