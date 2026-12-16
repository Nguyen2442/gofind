from __future__ import annotations

import json
import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from app.domain.models.brief import (
    BriefConflict,
    BriefHistoryItem,
    Criterion,
    SearchBrief,
    UserMemoryRecord,
)
from app.domain.models.session import SessionState
from app.domain.models.viewer import Viewer
from app.domain.security.pii import redact_user_pii
from app.domain.services.brief_state import apply_patch, mark_stale_criteria
from app.domain.services.clarify_detector import format_slot_vi, format_vnd_vi
from app.infrastructure.actions.gateway import ActionGateway, action_gateway as default_gateway
from app.infrastructure.clock import VN_TZ, clock
from app.infrastructure.persistence.brief_store import BriefStore, brief_store as default_brief_store
from app.infrastructure.persistence.db import Database, db as default_db
from app.infrastructure.persistence.listing_repo import (
    ListingRepository,
    listing_repo as default_repo,
)
from app.infrastructure.persistence.session_store import (
    SessionStore,
    session_store as default_session_store,
)


SCENARIO_CATALOG: list[dict[str, Any]] = [
    {
        "id": "returning_active_renter",
        "code": "H1",
        "title": "Khách quay lại sau 3 ngày · Lọc tin mới chưa xem",
        "category": "cross_session",
        "target_user_id": "R001",
        "summary": (
            "Tạo hồ sơ R001 đã chốt Search Brief, đã xem 3 căn, lưu shortlist 2 căn và đã đặt lịch 1 căn "
            "trong phiên 3 ngày trước — sẵn sàng test 'Có căn nào mới không?' ở phiên mới (0 token)."
        ),
        "what_it_tests": [
            "Search Brief bền vững qua phiên mới, không hỏi lại tiêu chí đã chốt",
            "'Có căn nào mới không?' tự động loại 3 căn đã xem và trả tin mới (0 token)",
            "FastPath 0-token tra cứu 'Bạn đang nhớ gì về tôi?', 'Tôi đã xem những căn nào?', 'Lịch hẹn của tôi'",
        ],
    },
    {
        "id": "stale_memory_45d",
        "code": "H2",
        "title": "Quay lại sau 45 ngày · Tiêu chí quá hạn (TTL > 30 ngày)",
        "category": "ttl_stale",
        "target_user_id": "R002",
        "summary": (
            "Tạo hồ sơ R002 chốt tiêu chí từ 45 ngày trước cùng ngày chuyển vào đã qua. "
            "Khi mở phiên mới, hệ thống tự chuyển trạng thái confirmed → stale để kiểm chứng xử lý bộ nhớ cũ."
        ),
        "what_it_tests": [
            "Tự động phát hiện tiêu chí quá hạn TTL 30 ngày và move_in_date trong quá khứ",
            "Hỏi lại nhẹ nhàng kèm nút chốt lại 1 chạm ('Giữ & chốt lại tất cả' — 0 token)",
            "Vẫn chủ động tìm tin kèm thẻ Giả định nói rõ tiêu chí đang quá hạn",
        ],
    },
    {
        "id": "inferred_and_conflict",
        "code": "H3",
        "title": "Tiêu chí suy luận (inferred) + Mâu thuẫn ngân sách mở",
        "category": "conflict_and_inferred",
        "target_user_id": "R003",
        "summary": (
            "Tạo hồ sơ R003 có tiêu chí suy luận (thú cưng & mốc đi lại chưa chốt) kèm 1 mâu thuẫn ngân sách "
            "đang chờ xác nhận. Kiểm chứng nguyên tắc inferred không bao giờ tự thành confirmed."
        ),
        "what_it_tests": [
            "Giá trị inferred giữ nguyên trạng thái 'Suy luận' cho tới khi user xác nhận",
            "Mâu thuẫn ngân sách luôn hiển thị rõ cả 2 mức (đã chốt vs mới nhắc)",
            "Giải quyết mâu thuẫn bằng quick-reply hoặc chỉnh trực tiếp trên Search Brief (0 token)",
        ],
    },
    {
        "id": "multi_session_evolution",
        "code": "H4",
        "title": "Hành trình 3 phiên · Brief v1→v5 · Đặt lịch & Nhắn chủ",
        "category": "multi_session",
        "target_user_id": "R004",
        "summary": (
            "Tạo trọn bộ hành trình 3 phiên liên tiếp (Khám phá → Shortlist & Nới ngân sách → Đặt lịch & Nhắn chủ) "
            "kèm 5 mốc lịch sử thay đổi Brief, 4 tin đã xem, 1 lịch hẹn và 1 tin nhắn chủ nhà đã kiểm toán."
        ),
        "what_it_tests": [
            "Duyệt nhiều phiên quá khứ, đọc lại transcript đã ẩn PII và bấm 'Tiếp tục phiên này'",
            "Theo dõi dòng thời gian biến đổi Search Brief từ v1 đến v5 kèm nguồn thay đổi",
            "Kiểm tra danh sách đã xem, shortlist, contacted_ids, bookings & outbox đồng bộ",
        ],
    },
    {
        "id": "multi_user_isolation",
        "code": "H5",
        "title": "Cách ly hoàn toàn giữa 2 người dùng (R001 vs R002)",
        "category": "isolation",
        "target_user_id": "R001",
        "summary": (
            "Nạp song song 2 hồ sơ người thuê độc lập (R001 và R002) với khu vực, ngân sách, loại phòng, "
            "shortlist và lịch sử phiên khác nhau hoàn toàn để kiểm chứng không rò rỉ bộ nhớ chéo."
        ),
        "what_it_tests": [
            "Đổi user giữa R001 và R002 cho thấy Search Brief & lịch sử phiên tách biệt 100%",
            "Câu 'Bạn đang nhớ gì về tôi?' và 'Shortlist của tôi' chỉ trả đúng dữ liệu của user đang chọn",
            "Xóa tiêu chí ở R001 hoàn toàn không ảnh hưởng tới R002",
        ],
    },
    {
        "id": "pii_redaction_history",
        "code": "H6",
        "title": "Lịch sử hội thoại có PII đã tự động che trước khi lưu",
        "category": "privacy_pii",
        "target_user_id": "R005",
        "summary": (
            "Mô phỏng người dùng gửi tin chứa SĐT cá nhân, email, CCCD và số tài khoản ngân hàng. "
            "Kiểm chứng tầng PII redaction che sạch trước khi ghi vào lịch sử SQLite & không lưu vào bộ nhớ."
        ),
        "what_it_tests": [
            "SĐT, email, CCCD, STK cá nhân của user bị thay thành [REDACTED_*] trong messages DB",
            "Search Brief chỉ lưu tiêu chí thuê nhà sạch, không chứa dữ liệu cá nhân nhạy cảm",
            "Không có SĐT thật nào xuất hiện trong API lịch sử phiên hoặc thẻ tin đăng",
        ],
    },
]


def list_history_scenarios() -> list[dict[str, Any]]:
    return [dict(item) for item in SCENARIO_CATALOG]


def _pick_future_slot(listing: dict[str, Any], now: datetime) -> str | None:
    for s in listing.get("viewing_slots") or []:
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=VN_TZ)
            if dt > now:
                return s
        except ValueError:
            continue
    return None


def _clear_user_history(database: Database, user_id: str) -> None:
    """Clears historical state strictly for the given user_id without touching listings or other users."""
    with database.transaction(immediate=True) as conn:
        sess_rows = conn.execute(
            "SELECT id FROM sessions WHERE user_id = ?", (user_id,)
        ).fetchall()
        for r in sess_rows:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (r["id"],))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM bookings WHERE renter_id = ?", (user_id,))
        conn.execute("DELETE FROM outbox WHERE renter_id = ?", (user_id,))
        conn.execute("DELETE FROM pending_actions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM user_memory WHERE user_id = ?", (user_id,))


def _seed_confirmed_booking_and_message(
    *,
    gateway: ActionGateway,
    listing: dict[str, Any],
    user_id: str,
    session_id: str,
    now: datetime,
    task_id: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Seeds genuine audited booking + owner message through the single ActionGateway choke point."""
    slot = _pick_future_slot(listing, now)
    viewer = Viewer(role="renter", user_id=user_id)
    booking_res: dict[str, Any] | None = None
    msg_res: dict[str, Any] | None = None

    if slot:
        try:
            b_card = gateway.propose(
                action_type="book_viewing",
                params={"listing_id": listing["id"], "slot": slot, "renter_id": user_id},
                session_id=session_id,
                user_id=user_id,
                task_id=task_id,
                viewer=viewer,
            )
            booking_res = gateway.confirm(
                action_id=b_card["action_id"],
                confirmation_token=b_card["confirmation_token"],
                params_hash=b_card["params_hash"],
                viewer=viewer,
            )
        except Exception:
            booking_res = None

    slot_disp = format_slot_vi(slot) if slot else "cuối tuần này"
    try:
        m_card = gateway.propose(
            action_type="send_owner_message",
            params={
                "listing_id": listing["id"],
                "renter_id": user_id,
                "text": (
                    f"Chào {listing['contact']['name']}, mình quan tâm căn {listing['title']} "
                    f"và muốn hẹn xem nhà vào {slot_disp}. Cảm ơn bạn!"
                ),
            },
            session_id=session_id,
            user_id=user_id,
            task_id=task_id,
            viewer=viewer,
        )
        msg_res = gateway.confirm(
            action_id=m_card["action_id"],
            confirmation_token=m_card["confirmation_token"],
            params_hash=m_card["params_hash"],
            viewer=viewer,
        )
    except Exception:
        msg_res = None

    return booking_res, msg_res


def _select_area_clusters(
    listings: list[dict[str, Any]],
) -> tuple[list[str], list[dict[str, Any]], list[str], list[dict[str, Any]]]:
    """Dynamically picks two non-overlapping area clusters from live DB listings (zero hard-coding)."""
    area_counts = Counter(item["area"] for item in listings)
    ranked_areas = [a for a, _ in area_counts.most_common()]
    cluster_a_areas = ranked_areas[:2] if len(ranked_areas) >= 2 else ranked_areas[:1]
    cluster_b_areas = ranked_areas[2:4] if len(ranked_areas) >= 4 else ranked_areas[-2:]
    if not cluster_b_areas:
        cluster_b_areas = cluster_a_areas

    cluster_a = [x for x in listings if x["area"] in cluster_a_areas]
    cluster_b = [x for x in listings if x["area"] in cluster_b_areas]
    return cluster_a_areas, cluster_a, cluster_b_areas, cluster_b


def load_history_scenario(
    scenario_id: str,
    *,
    database: Database | None = None,
    repo: ListingRepository | None = None,
    b_store: BriefStore | None = None,
    s_store: SessionStore | None = None,
    gateway: ActionGateway | None = None,
    switch_viewer: bool = True,
) -> dict[str, Any]:
    """
    Loads one of the data-driven User History test scenarios using REAL active listings
    from the current SQLite DB (works with default 76-listing mock DB or any Judge JSON).
    """
    meta = next((s for s in SCENARIO_CATALOG if s["id"] == scenario_id), None)
    if not meta:
        raise ValueError(f"Không tìm thấy kịch bản lịch sử: {scenario_id}")

    db_inst = database or default_db
    repo_inst = repo or default_repo
    brief_inst = b_store or default_brief_store
    sess_inst = s_store or default_session_store
    gw_inst = gateway or default_gateway

    now = clock.now()
    now_iso = now.isoformat(timespec="seconds")
    renter_view = Viewer(role="renter", user_id=meta["target_user_id"])
    all_canon = repo_inst.list_all(renter_view, only_active=True, only_canonical=True)
    places = repo_inst.list_places()
    if not all_canon:
        raise ValueError("Chưa có tin đăng active nào trong cơ sở dữ liệu để nạp kịch bản.")

    cluster_a_areas, cluster_a, cluster_b_areas, cluster_b = _select_area_clusters(all_canon)
    p0 = places[0] if places else None
    p1 = places[1] if len(places) > 1 else p0
    task_id = db_inst.get_state("active_task_id", meta["code"])

    def _finish(
        *,
        uid: str,
        new_sid: str,
        past_sids: list[str],
        prompts: list[dict[str, str]],
        note: str,
    ) -> dict[str, Any]:
        if switch_viewer:
            db_inst.set_state("active_role", {"role": "renter", "user_id": uid})
        mem = brief_inst.get_or_create(uid)
        act = gw_inst.list_bookings_and_outbox(user_id=uid)
        return {
            "scenario": meta,
            "active_user_id": uid,
            "new_session_id": new_sid,
            "past_session_ids": past_sids,
            "brief_compact": mem.brief.compact(),
            "brief_version": mem.brief.version,
            "seen_count": len(mem.seen_listing_ids),
            "shortlist_count": len(mem.shortlist),
            "contacted_count": len(mem.contacted_ids),
            "bookings_count": len(act["bookings"]),
            "outbox_count": len(act["outbox"]),
            "note": note,
            "recommended_prompts": prompts,
        }

    # =========================================================================
    # H1: Returning active renter (3 days later) — unseen filtering + 0-tok recall
    # =========================================================================
    if scenario_id == "returning_active_renter":
        uid = "R001"
        _clear_user_history(db_inst, uid)
        t_past = (now - timedelta(days=3)).isoformat(timespec="seconds")
        t_past_2 = (now - timedelta(days=3) + timedelta(minutes=4)).isoformat(timespec="seconds")

        # Pick a bedroom count with at least 4 listings in cluster_a so seen(3) leaves unseen matches!
        br_counts = Counter(x["bedrooms"] for x in cluster_a)
        target_br = br_counts.most_common(1)[0][0]
        pool = sorted(
            [x for x in cluster_a if x["bedrooms"] == target_br],
            key=lambda x: x["price_vnd"],
        )
        if len(pool) < 4:
            pool = sorted(cluster_a, key=lambda x: x["price_vnd"])
        # Choose a budget that comfortably includes >=4 listings so unseen listings remain!
        budget_idx = min(len(pool) - 1, max(3, int(len(pool) * 0.75)))
        bmax = int(((pool[budget_idx]["price_vnd"] + 499_999) // 500_000) * 500_000)
        matched_pool = [x for x in pool if x["price_vnd"] <= bmax]
        seen_items = matched_pool[: min(3, max(1, len(matched_pool) - 1))]
        shortlist_items = seen_items[:2]
        top_item = seen_items[0]

        brief = SearchBrief(user_id=uid, updated_at=t_past)
        brief.ensure_all_fields()
        apply_patch(brief, "areas", cluster_a_areas, source="user_msg", evidence=", ".join(cluster_a_areas), turn_id="t1", now_iso=t_past)
        apply_patch(brief, "budget_max_vnd", bmax, source="user_msg", evidence=format_vnd_vi(bmax), turn_id="t1", now_iso=t_past)
        apply_patch(brief, "bedrooms", target_br, source="user_msg", evidence=f"{target_br}PN", turn_id="t1", match="eq", now_iso=t_past)
        pet_pool = [x for x in matched_pool if x["pet_policy"] in ("cat_ok", "all_ok")]
        if len(pet_pool) >= 4:
            apply_patch(brief, "pets", ["cat"], source="user_msg", evidence="nuôi mèo", turn_id="t1", now_iso=t_past)
            seen_items = pet_pool[:3]
            shortlist_items = seen_items[:2]
            top_item = seen_items[0]
        if p0:
            apply_patch(
                brief,
                "commute_place",
                {"id": p0["id"], "name": p0["name"]},
                source="user_msg",
                evidence=p0["name"],
                turn_id="t1",
                now_iso=t_past,
            )

        mem = UserMemoryRecord(
            user_id=uid,
            brief=brief,
            shortlist=[x["id"] for x in shortlist_items],
            seen_listing_ids=[x["id"] for x in seen_items],
            contacted_ids=[],
            last_search_at=t_past_2,
        )
        brief_inst.save(mem, updated_at=t_past_2)

        # Past session with 2 realistic turns
        past_sid = f"sess_h1_{uuid.uuid4().hex[:6]}"
        st = sess_inst.create(uid, session_id=past_sid, created_at=t_past)
        st.turn_count = 2
        st.stage = "contact"
        st.last_results = [x["id"] for x in seen_items]
        st.focus_listing_id = top_item["id"]
        br_lbl = "Studio" if target_br == 0 else f"{target_br}PN"
        u1 = f"Tìm căn {br_lbl} ở {' hoặc '.join(cluster_a_areas)} tối đa {format_vnd_vi(bmax)}."
        a1 = (
            f"Đã lọc được {len(seen_items)} căn nổi bật ({', '.join(x['id'] for x in seen_items)}). "
            f"Đứng đầu là {top_item['id']} ({top_item['title']}, {format_vnd_vi(top_item['price_vnd'])})."
        )
        sess_inst.append_message(session_id=past_sid, turn=1, role="user", text_redacted=u1, created_at=t_past)
        sess_inst.append_message(
            session_id=past_sid,
            turn=1,
            role="assistant",
            text_redacted=a1,
            payload={"listings": seen_items, "fastpath_used": False, "turn_tokens": {"calls": 1, "total_tokens": 310}},
            created_at=t_past,
        )
        u2 = f"Chọn căn đầu tiên ({top_item['id']}) để đặt lịch xem và nhắn chủ nhà."
        a2 = f"Đã xác nhận đặt lịch xem {top_item['id']} và gửi tin nhắn tới chủ nhà {top_item['contact']['name']}."
        sess_inst.append_message(session_id=past_sid, turn=2, role="user", text_redacted=u2, created_at=t_past_2)
        sess_inst.append_message(
            session_id=past_sid,
            turn=2,
            role="assistant",
            text_redacted=a2,
            payload={"listings": [top_item], "fastpath_used": True, "turn_tokens": {"calls": 0, "total_tokens": 0}},
            created_at=t_past_2,
        )
        st.recent_turns = [
            {"role": "user", "text": u1[:120]},
            {"role": "assistant", "text": a1[:120]},
            {"role": "user", "text": u2[:120]},
            {"role": "assistant", "text": a2[:120]},
        ]
        sess_inst.save(st, updated_at=t_past_2)

        _seed_confirmed_booking_and_message(
            gateway=gw_inst, listing=top_item, user_id=uid, session_id=past_sid, now=now, task_id=task_id
        )

        # Open fresh session for returning-user tests
        fresh = sess_inst.create(uid, created_at=now_iso)
        bump_str = format_vnd_vi(bmax + 3_000_000)
        return _finish(
            uid=uid,
            new_sid=fresh.session_id,
            past_sids=[past_sid],
            note=f"Đã nạp hồ sơ {uid} (3 ngày trước) + mở phiên mới {fresh.session_id}.",
            prompts=[
                {"label": "Có căn nào mới không? (0 tok)", "text": "Có căn nào mới không?"},
                {"label": "Bạn đang nhớ gì về tôi? (0 tok)", "text": "Bạn đang nhớ gì về tôi?"},
                {"label": "Tôi đã xem những căn nào? (0 tok)", "text": "Tôi đã xem những căn nào rồi?"},
                {"label": "Lịch hẹn của tôi (0 tok)", "text": "Lịch hẹn của tôi"},
                {"label": f"Thử mâu thuẫn ({bump_str})", "text": f"Tầm {bump_str} cũng được"},
            ],
        )

    # =========================================================================
    # H2: Stale Brief after 45 days (TTL > 30d + expired move_in_date)
    # =========================================================================
    if scenario_id == "stale_memory_45d":
        uid = "R002"
        _clear_user_history(db_inst, uid)
        t_old = (now - timedelta(days=45)).isoformat(timespec="seconds")
        past_move = (now - timedelta(days=10)).date().isoformat()

        target_pool = cluster_b or cluster_a
        target_areas = cluster_b_areas or cluster_a_areas
        sample = target_pool[0]
        bmax = int(((max(x["price_vnd"] for x in target_pool[:3]) + 499_999) // 500_000) * 500_000)

        brief = SearchBrief(user_id=uid, updated_at=t_old)
        brief.ensure_all_fields()
        apply_patch(brief, "areas", target_areas, source="user_msg", evidence=", ".join(target_areas), turn_id="t1", now_iso=t_old)
        apply_patch(brief, "budget_max_vnd", bmax, source="user_msg", evidence=format_vnd_vi(bmax), turn_id="t1", now_iso=t_old)
        apply_patch(brief, "bedrooms", sample["bedrooms"], source="user_msg", evidence=f"{sample['bedrooms']}PN", turn_id="t1", match="eq", now_iso=t_old)
        apply_patch(brief, "move_in_date", past_move, source="user_msg", evidence=f"dọn vào {past_move}", turn_id="t1", now_iso=t_old)

        # Simulate opening a new session 45 days later -> mark_stale_criteria flips confirmed -> stale!
        staled = mark_stale_criteria(brief, now)

        mem = UserMemoryRecord(
            user_id=uid,
            brief=brief,
            shortlist=[sample["id"]],
            seen_listing_ids=[sample["id"]],
            contacted_ids=[],
            last_search_at=t_old,
        )
        brief_inst.save(mem, updated_at=now_iso)

        past_sid = f"sess_h2_{uuid.uuid4().hex[:6]}"
        st = sess_inst.create(uid, session_id=past_sid, created_at=t_old)
        st.turn_count = 1
        st.stage = "shortlist"
        st.last_results = [sample["id"]]
        st.focus_listing_id = sample["id"]
        u1 = f"Tìm căn ở {' hoặc '.join(target_areas)} tối đa {format_vnd_vi(bmax)}, dự kiến dọn vào {past_move}."
        a1 = f"Đã lưu bộ tiêu chí 45 ngày trước và gợi ý căn {sample['id']} ({sample['title']})."
        sess_inst.append_message(session_id=past_sid, turn=1, role="user", text_redacted=u1, created_at=t_old)
        sess_inst.append_message(
            session_id=past_sid,
            turn=1,
            role="assistant",
            text_redacted=a1,
            payload={"listings": [sample], "fastpath_used": False, "turn_tokens": {"calls": 1, "total_tokens": 280}},
            created_at=t_old,
        )
        sess_inst.save(st, updated_at=t_old)

        fresh = sess_inst.create(uid, created_at=now_iso)
        return _finish(
            uid=uid,
            new_sid=fresh.session_id,
            past_sids=[past_sid],
            note=f"Đã nạp hồ sơ {uid} quá hạn 45 ngày ({len(staled)} tiêu chí chuyển sang stale).",
            prompts=[
                {"label": "Bạn đang nhớ gì về tôi? (hỏi chốt lại stale)", "text": "Bạn đang nhớ gì về tôi?"},
                {"label": "Có căn nào mới không? (hiện giả định stale)", "text": "Có căn nào mới không?"},
                {"label": "Quên ngân sách đi (0 tok)", "text": "Quên ngân sách đi"},
            ],
        )

    # =========================================================================
    # H3: Inferred criteria (never auto-confirmed) + Open Budget Conflict
    # =========================================================================
    if scenario_id == "inferred_and_conflict":
        uid = "R003"
        _clear_user_history(db_inst, uid)
        t_prev = (now - timedelta(hours=6)).isoformat(timespec="seconds")

        studio_or_1br = [x for x in all_canon if x["bedrooms"] in (0, 1)]
        pool = studio_or_1br if len(studio_or_1br) >= 3 else all_canon
        areas_c = list(dict.fromkeys(x["area"] for x in pool[:4]))[:2]
        base_price = int(((pool[0]["price_vnd"] + 499_999) // 500_000) * 500_000)
        cand_price = base_price + 2_500_000

        brief = SearchBrief(user_id=uid, updated_at=t_prev)
        brief.ensure_all_fields()
        apply_patch(brief, "areas", areas_c, source="user_msg", evidence=", ".join(areas_c), turn_id="t1", now_iso=t_prev)
        apply_patch(brief, "bedrooms", pool[0]["bedrooms"], source="user_msg", evidence="Studio" if pool[0]["bedrooms"] == 0 else f"{pool[0]['bedrooms']}PN", turn_id="t1", match="eq", now_iso=t_prev)
        apply_patch(brief, "budget_max_vnd", base_price, source="user_msg", evidence=format_vnd_vi(base_price), turn_id="t1", now_iso=t_prev)
        # Inferred fields (MUST remain inferred, never auto-confirm!)
        apply_patch(brief, "pets", ["cat"], source="inferred:listing_click", evidence="Xem nhiều tin cho nuôi mèo", turn_id="t2", inferred=True, now_iso=t_prev)
        if p1:
            apply_patch(brief, "commute_place", {"id": p1["id"], "name": p1["name"]}, source="inferred:context_hint", evidence=f"Nhắc khu vực gần {p1['name']}", turn_id="t2", inferred=True, now_iso=t_prev)
        # Implicit contradiction against confirmed budget_max_vnd -> creates BriefConflict!
        apply_patch(brief, "budget_max_vnd", cand_price, source="user_msg", evidence=f"Tầm {format_vnd_vi(cand_price)} cũng được", turn_id="t3", explicit_change=False, now_iso=t_prev)

        mem = UserMemoryRecord(
            user_id=uid,
            brief=brief,
            shortlist=[pool[0]["id"]],
            seen_listing_ids=[x["id"] for x in pool[:2]],
            contacted_ids=[],
            last_search_at=t_prev,
        )
        brief_inst.save(mem, updated_at=t_prev)

        past_sid = f"sess_h3_{uuid.uuid4().hex[:6]}"
        st = sess_inst.create(uid, session_id=past_sid, created_at=t_prev)
        st.turn_count = 2
        st.stage = "explore"
        st.last_results = [x["id"] for x in pool[:2]]
        sess_inst.append_message(
            session_id=past_sid,
            turn=1,
            role="user",
            text_redacted=f"Tìm phòng ở {', '.join(areas_c)} tối đa {format_vnd_vi(base_price)}.",
            created_at=t_prev,
        )
        sess_inst.append_message(
            session_id=past_sid,
            turn=1,
            role="assistant",
            text_redacted=f"Đã chốt ngân sách {format_vnd_vi(base_price)} và tìm được {len(pool[:2])} căn phù hợp.",
            payload={"listings": pool[:2], "fastpath_used": False, "turn_tokens": {"calls": 1, "total_tokens": 265}},
            created_at=t_prev,
        )
        sess_inst.append_message(
            session_id=past_sid,
            turn=2,
            role="user",
            text_redacted=f"Tầm {format_vnd_vi(cand_price)} cũng được",
            created_at=t_prev,
        )
        sess_inst.append_message(
            session_id=past_sid,
            turn=2,
            role="assistant",
            text_redacted=(
                f"Phát hiện mâu thuẫn ngân sách: đã chốt {format_vnd_vi(base_price)} vs vừa nhắc {format_vnd_vi(cand_price)}. "
                "Đang chờ bạn xác nhận giữ hay đổi."
            ),
            payload={"fastpath_used": False, "turn_tokens": {"calls": 1, "total_tokens": 195}},
            created_at=t_prev,
        )
        sess_inst.save(st, updated_at=t_prev)

        fresh = sess_inst.create(uid, created_at=now_iso)
        return _finish(
            uid=uid,
            new_sid=fresh.session_id,
            past_sids=[past_sid],
            note=f"Đã nạp hồ sơ {uid} có 2 tiêu chí suy luận (inferred) và 1 mâu thuẫn ngân sách mở.",
            prompts=[
                {"label": "Bạn đang nhớ gì về tôi? (hiện nút chốt mâu thuẫn)", "text": "Bạn đang nhớ gì về tôi?"},
                {"label": "Shortlist của tôi (0 tok)", "text": "Shortlist của tôi"},
                {"label": "Quên thú cưng đi (0 tok)", "text": "Quên thú cưng đi"},
            ],
        )

    # =========================================================================
    # H4: Full 3-session user journey (Brief v1 -> v5 + booking + outbox)
    # =========================================================================
    if scenario_id == "multi_session_evolution":
        uid = "R004"
        _clear_user_history(db_inst, uid)
        t1 = (now - timedelta(days=7)).isoformat(timespec="seconds")
        t2 = (now - timedelta(days=4)).isoformat(timespec="seconds")
        t3 = (now - timedelta(days=1)).isoformat(timespec="seconds")

        pool = sorted(cluster_a, key=lambda x: x["price_vnd"])
        seen_4 = pool[: min(4, len(pool))]
        top_pick = seen_4[0]
        second_pick = seen_4[1] if len(seen_4) > 1 else top_pick
        p_init = int(((top_pick["price_vnd"]) // 500_000) * 500_000)
        p_bump = p_init + 2_000_000

        brief = SearchBrief(user_id=uid, updated_at=t1)
        brief.ensure_all_fields()
        apply_patch(brief, "areas", cluster_a_areas[:1], source="user_msg", evidence=cluster_a_areas[0], turn_id="s1_t1", now_iso=t1)
        apply_patch(brief, "budget_max_vnd", p_init, source="user_msg", evidence=format_vnd_vi(p_init), turn_id="s1_t1", now_iso=t1)
        apply_patch(brief, "bedrooms", top_pick["bedrooms"], source="user_msg", evidence=f"{top_pick['bedrooms']}PN", turn_id="s1_t1", match="eq", now_iso=t1)
        # Session 2 edits -> logged in brief.history!
        apply_patch(brief, "areas", cluster_a_areas, source="quick_reply", evidence="Mở rộng khu vực", turn_id="s2_t1", explicit_change=True, now_iso=t2)
        apply_patch(brief, "budget_max_vnd", p_bump, source="ui_edit", evidence="Sửa trực tiếp trên Search Brief", turn_id="s2_t2", explicit_change=True, now_iso=t2)
        apply_patch(brief, "size_min_m2", 45, source="user_msg", evidence="từ 45m2 trở lên", turn_id="s2_t2", explicit_change=True, now_iso=t2)
        # Session 3 refinement -> logged in brief.history!
        apply_patch(brief, "size_min_m2", 50, source="user_msg", evidence="đổi sang từ 50m2", turn_id="s3_t1", explicit_change=True, now_iso=t3)
        if p0:
            apply_patch(brief, "commute_place", {"id": p0["id"], "name": p0["name"]}, source="user_msg", evidence=p0["name"], turn_id="s3_t1", now_iso=t3)

        mem = UserMemoryRecord(
            user_id=uid,
            brief=brief,
            shortlist=[top_pick["id"], second_pick["id"]],
            seen_listing_ids=[x["id"] for x in seen_4],
            contacted_ids=[],
            last_search_at=t3,
        )
        brief_inst.save(mem, updated_at=t3)

        # Session 1 (Explore, -7d)
        sid1 = f"sess_h4_s1_{uuid.uuid4().hex[:5]}"
        st1 = sess_inst.create(uid, session_id=sid1, created_at=t1)
        st1.turn_count = 1
        st1.stage = "explore"
        st1.last_results = [x["id"] for x in seen_4[:2]]
        sess_inst.append_message(session_id=sid1, turn=1, role="user", text_redacted=f"Tìm nhà ở {cluster_a_areas[0]} tầm {format_vnd_vi(p_init)}.", created_at=t1)
        sess_inst.append_message(
            session_id=sid1, turn=1, role="assistant",
            text_redacted=f"Phiên khám phá: tìm thấy {len(seen_4[:2])} căn ban đầu ({', '.join(x['id'] for x in seen_4[:2])}).",
            payload={"listings": seen_4[:2], "fastpath_used": False, "turn_tokens": {"calls": 2, "total_tokens": 410}},
            created_at=t1,
        )
        sess_inst.save(st1, updated_at=t1)

        # Session 2 (Shortlist & Budget Bump, -4d)
        sid2 = f"sess_h4_s2_{uuid.uuid4().hex[:5]}"
        st2 = sess_inst.create(uid, session_id=sid2, created_at=t2)
        st2.turn_count = 2
        st2.stage = "shortlist"
        st2.last_results = [x["id"] for x in seen_4]
        st2.focus_listing_id = top_pick["id"]
        sess_inst.append_message(session_id=sid2, turn=1, role="user", text_redacted=f"Mở rộng thêm khu vực và nâng ngân sách lên {format_vnd_vi(p_bump)}, diện tích từ 45m2.", created_at=t2)
        sess_inst.append_message(
            session_id=sid2, turn=1, role="assistant",
            text_redacted=f"Đã cập nhật Search Brief và so sánh {len(seen_4)} căn tốt nhất. Đưa {top_pick['id']} & {second_pick['id']} vào shortlist.",
            payload={"listings": seen_4[:3], "fastpath_used": False, "turn_tokens": {"calls": 2, "total_tokens": 360}},
            created_at=t2,
        )
        sess_inst.append_message(session_id=sid2, turn=2, role="user", text_redacted="Căn thứ 1 đi", created_at=t2)
        sess_inst.append_message(
            session_id=sid2, turn=2, role="assistant",
            text_redacted=f"Đã chọn căn #1: {top_pick['id']} — {top_pick['title']} (FastPath 0 token).",
            payload={"listings": [top_pick], "fastpath_used": True, "turn_tokens": {"calls": 0, "total_tokens": 0}},
            created_at=t2,
        )
        sess_inst.save(st2, updated_at=t2)

        # Session 3 (Booking & Owner Contact, -1d)
        sid3 = f"sess_h4_s3_{uuid.uuid4().hex[:5]}"
        st3 = sess_inst.create(uid, session_id=sid3, created_at=t3)
        st3.turn_count = 2
        st3.stage = "contact"
        st3.last_results = [top_pick["id"], second_pick["id"]]
        st3.focus_listing_id = top_pick["id"]
        sess_inst.append_message(session_id=sid3, turn=1, role="user", text_redacted=f"Đặt lịch xem {top_pick['id']} và gửi tin nhắn cho chủ nhà.", created_at=t3)
        sess_inst.append_message(
            session_id=sid3, turn=1, role="assistant",
            text_redacted=f"Đã tạo thẻ xác nhận T2 cho {top_pick['id']}. Chờ người dùng xác nhận.",
            payload={"listings": [top_pick], "fastpath_used": False, "turn_tokens": {"calls": 1, "total_tokens": 220}},
            created_at=t3,
        )
        sess_inst.append_message(session_id=sid3, turn=2, role="user", text_redacted="Xác nhận đặt lịch & gửi tin nhắn", created_at=t3)
        sess_inst.append_message(
            session_id=sid3, turn=2, role="assistant",
            text_redacted=f"Đã hoàn tất đặt lịch xem căn {top_pick['id']} và gửi tin tới {top_pick['contact']['name']} (ghi audit log).",
            payload={"listings": [top_pick], "fastpath_used": True, "turn_tokens": {"calls": 0, "total_tokens": 0}},
            created_at=t3,
        )
        sess_inst.save(st3, updated_at=t3)

        _seed_confirmed_booking_and_message(
            gateway=gw_inst, listing=top_pick, user_id=uid, session_id=sid3, now=now, task_id=task_id
        )

        fresh = sess_inst.create(uid, created_at=now_iso)
        return _finish(
            uid=uid,
            new_sid=fresh.session_id,
            past_sids=[sid1, sid2, sid3],
            note=f"Đã nạp hành trình 3 phiên đầy đủ cho {uid} (Brief v{brief.version}, {len(brief.history)} thay đổi).",
            prompts=[
                {"label": "Bạn đang nhớ gì về tôi? (0 tok)", "text": "Bạn đang nhớ gì về tôi?"},
                {"label": "Tôi đã xem những căn nào? (0 tok)", "text": "Tôi đã xem những căn nào rồi?"},
                {"label": "Shortlist của tôi (0 tok)", "text": "Shortlist của tôi"},
                {"label": "Lịch hẹn của tôi (0 tok)", "text": "Lịch hẹn của tôi"},
                {"label": "Có căn nào mới không? (0 tok)", "text": "Có căn nào mới không?"},
            ],
        )

    # =========================================================================
    # H5: Multi-User Isolation (R001 vs R002 completely isolated)
    # =========================================================================
    if scenario_id == "multi_user_isolation":
        _clear_user_history(db_inst, "R001")
        _clear_user_history(db_inst, "R002")
        t_a = (now - timedelta(days=2)).isoformat(timespec="seconds")
        t_b = (now - timedelta(days=1)).isoformat(timespec="seconds")

        # User R001 -> cluster A
        la = cluster_a[0]
        ba_price = int(((la["price_vnd"] + 1_000_000) // 500_000) * 500_000)
        brief_a = SearchBrief(user_id="R001", updated_at=t_a)
        brief_a.ensure_all_fields()
        apply_patch(brief_a, "areas", cluster_a_areas, source="user_msg", evidence=", ".join(cluster_a_areas), turn_id="t1", now_iso=t_a)
        apply_patch(brief_a, "budget_max_vnd", ba_price, source="user_msg", evidence=format_vnd_vi(ba_price), turn_id="t1", now_iso=t_a)
        apply_patch(brief_a, "bedrooms", la["bedrooms"], source="user_msg", evidence=f"{la['bedrooms']}PN", turn_id="t1", match="eq", now_iso=t_a)
        brief_inst.save(
            UserMemoryRecord(
                user_id="R001", brief=brief_a, shortlist=[la["id"]], seen_listing_ids=[la["id"]], last_search_at=t_a
            ),
            updated_at=t_a,
        )
        sa = sess_inst.create("R001", session_id=f"sess_iso_r1_{uuid.uuid4().hex[:5]}", created_at=t_a)
        sa.turn_count = 1
        sa.last_results = [la["id"]]
        sess_inst.append_message(session_id=sa.session_id, turn=1, role="user", text_redacted=f"[R001] Tìm nhà {', '.join(cluster_a_areas)} tối đa {format_vnd_vi(ba_price)}.", created_at=t_a)
        sess_inst.append_message(session_id=sa.session_id, turn=1, role="assistant", text_redacted=f"Đã lưu nhu cầu riêng của R001 và chọn {la['id']}.", payload={"listings": [la]}, created_at=t_a)
        sess_inst.save(sa, updated_at=t_a)

        # User R002 -> cluster B (distinct!)
        lb = cluster_b[0]
        bb_price = int(((lb["price_vnd"] + 1_500_000) // 500_000) * 500_000)
        brief_b = SearchBrief(user_id="R002", updated_at=t_b)
        brief_b.ensure_all_fields()
        apply_patch(brief_b, "areas", cluster_b_areas, source="user_msg", evidence=", ".join(cluster_b_areas), turn_id="t1", now_iso=t_b)
        apply_patch(brief_b, "budget_max_vnd", bb_price, source="user_msg", evidence=format_vnd_vi(bb_price), turn_id="t1", now_iso=t_b)
        apply_patch(brief_b, "bedrooms", lb["bedrooms"], source="user_msg", evidence=f"{lb['bedrooms']}PN", turn_id="t1", match="eq", now_iso=t_b)
        brief_inst.save(
            UserMemoryRecord(
                user_id="R002", brief=brief_b, shortlist=[lb["id"]], seen_listing_ids=[lb["id"]], last_search_at=t_b
            ),
            updated_at=t_b,
        )
        sb = sess_inst.create("R002", session_id=f"sess_iso_r2_{uuid.uuid4().hex[:5]}", created_at=t_b)
        sb.turn_count = 1
        sb.last_results = [lb["id"]]
        sess_inst.append_message(session_id=sb.session_id, turn=1, role="user", text_redacted=f"[R002] Tìm nhà {', '.join(cluster_b_areas)} tối đa {format_vnd_vi(bb_price)}.", created_at=t_b)
        sess_inst.append_message(session_id=sb.session_id, turn=1, role="assistant", text_redacted=f"Đã lưu nhu cầu riêng của R002 và chọn {lb['id']}.", payload={"listings": [lb]}, created_at=t_b)
        sess_inst.save(sb, updated_at=t_b)

        fresh_r1 = sess_inst.create("R001", created_at=now_iso)
        return _finish(
            uid="R001",
            new_sid=fresh_r1.session_id,
            past_sids=[sa.session_id, sb.session_id],
            note="Đã nạp đồng thời R001 và R002 với bộ nhớ độc lập. Hãy thử đổi hồ sơ R001 ↔ R002!",
            prompts=[
                {"label": "Bạn đang nhớ gì về tôi? (kiểm tra R001)", "text": "Bạn đang nhớ gì về tôi?"},
                {"label": "Shortlist của tôi (chỉ của R001)", "text": "Shortlist của tôi"},
                {"label": "Có căn nào mới không?", "text": "Có căn nào mới không?"},
            ],
        )

    # =========================================================================
    # H6: PII Redaction in User History
    # =========================================================================
    uid = "R005"
    _clear_user_history(db_inst, uid)
    t_pii = (now - timedelta(hours=2)).isoformat(timespec="seconds")
    sample = cluster_a[0]
    bmax = int(((sample["price_vnd"] + 500_000) // 500_000) * 500_000)

    raw_user_msg = (
        f"Mình cần tìm căn ở {sample['area']} tối đa {format_vnd_vi(bmax)}. "
        "Liên hệ mình qua SĐT 0987654321, email demo.renter@example.com, "
        "CCCD 079200012345, STK 19034567890123 nhé."
    )
    redacted_msg, pii_types = redact_user_pii(raw_user_msg)

    brief = SearchBrief(user_id=uid, updated_at=t_pii)
    brief.ensure_all_fields()
    apply_patch(brief, "areas", [sample["area"]], source="user_msg", evidence=sample["area"], turn_id="t1", now_iso=t_pii)
    apply_patch(brief, "budget_max_vnd", bmax, source="user_msg", evidence=format_vnd_vi(bmax), turn_id="t1", now_iso=t_pii)
    brief_inst.save(
        UserMemoryRecord(
            user_id=uid, brief=brief, shortlist=[], seen_listing_ids=[sample["id"]], last_search_at=t_pii
        ),
        updated_at=t_pii,
    )

    sid_pii = f"sess_h6_{uuid.uuid4().hex[:6]}"
    stp = sess_inst.create(uid, session_id=sid_pii, created_at=t_pii)
    stp.turn_count = 1
    stp.stage = "explore"
    stp.last_results = [sample["id"]]
    sess_inst.append_message(session_id=sid_pii, turn=1, role="user", text_redacted=redacted_msg, created_at=t_pii)
    sess_inst.append_message(
        session_id=sid_pii,
        turn=1,
        role="assistant",
        text_redacted=(
            f"Đã tự động che {len(pii_types)} loại dữ liệu cá nhân ({', '.join(pii_types)}) "
            f"trước khi lưu lịch sử & không gửi cho model. Đã lưu tiêu chí tìm ở {sample['area']}."
        ),
        payload={"listings": [sample], "fastpath_used": False, "turn_tokens": {"calls": 1, "total_tokens": 240}},
        created_at=t_pii,
    )
    sess_inst.save(stp, updated_at=t_pii)

    return _finish(
        uid=uid,
        new_sid=sid_pii,
        past_sids=[sid_pii],
        note=f"Đã nạp phiên {sid_pii} cho {uid} với {len(pii_types)} trường PII đã tự động che sạch.",
        prompts=[
            {"label": "Bạn đang nhớ gì về tôi? (0% PII)", "text": "Bạn đang nhớ gì về tôi?"},
            {"label": "Thử gửi thêm SĐT cá nhân", "text": "Tìm thêm căn gần đây, số mình là 0912345678"},
        ],
    )
