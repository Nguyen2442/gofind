from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from app.infrastructure.persistence.audit import append_audit_in_tx
from app.infrastructure.actions.executors import (
    _execute_book_viewing_in_tx,
    _execute_send_owner_message_in_tx,
)
from app.domain.services.clarify_detector import format_slot_vi
from app.infrastructure.clock import VN_TZ, clock
from app.config import ACTION_TOKEN_TTL_MINUTES
from app.domain.services.risk import RiskTier
from app.domain.security.masking import mask_phones_in_text
from app.infrastructure.persistence.listing_repo import Viewer
from app.infrastructure.persistence.db import Database, db as default_db

T2ActionType = Literal["book_viewing", "send_owner_message"]
T3ActionTypes = {"deposit", "sign_contract", "transfer_money"}


class ActionGatewayError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def canonical_json(params: dict[str, Any]) -> str:
    return json.dumps(params, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ActionGateway:
    """
    SINGLE AUTHORITATIVE GATE for all T2/T3 actions.
    - Tokens are bound to canonical params_hash and single-use.
    - Server stores ONLY sha256(token) and executes ONLY stored DB params.
    - Revising params supersedes old token and issues a fresh one (and syncs linked draft card at 0 LLM tokens).
    - T3 financial/legal actions are strictly blocked with audit trail.
    """

    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db

    def _validate_t2_params_in_tx(
        self, conn: sqlite3.Connection, action_type: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        listing_id = params.get("listing_id")
        if not listing_id:
            raise ActionGatewayError(422, "VALIDATION_ERROR", "Thiếu listing_id.")
        row = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
        if not row:
            raise ActionGatewayError(404, "LISTING_NOT_FOUND", f"Không tìm thấy tin đăng {listing_id}.")
        if row["status"] != "active":
            raise ActionGatewayError(409, "LISTING_INACTIVE", f"Tin đăng {listing_id} không còn hoạt động.")

        if action_type == "book_viewing":
            slot = params.get("slot")
            renter_id = params.get("renter_id")
            if not slot or not renter_id:
                raise ActionGatewayError(422, "VALIDATION_ERROR", "Thiếu slot hoặc renter_id.")
            valid_slots = json.loads(row["viewing_slots_json"])
            if slot not in valid_slots:
                raise ActionGatewayError(
                    422,
                    "INVALID_SLOT",
                    f"Khung giờ {slot} không có trong lịch trống của căn {listing_id}.",
                    {"valid_slots": valid_slots},
                )
            slot_dt = datetime.fromisoformat(slot)
            if slot_dt.tzinfo is None:
                slot_dt = slot_dt.replace(tzinfo=VN_TZ)
            if slot_dt <= clock.now():
                raise ActionGatewayError(422, "SLOT_IN_PAST", "Khung giờ xem nhà phải ở tương lai.")
            booked = conn.execute(
                "SELECT id FROM bookings WHERE listing_id = ? AND slot = ?",
                (listing_id, slot),
            ).fetchone()
            if booked:
                raise ActionGatewayError(409, "SLOT_UNAVAILABLE", "Khung giờ này đã có người đặt.")
            return {
                "listing_id": listing_id,
                "listing_title": row["title"],
                "slot": slot,
                "renter_id": renter_id,
            }

        if action_type == "send_owner_message":
            text = (params.get("text") or "").strip()
            renter_id = params.get("renter_id")
            if not text or not renter_id:
                raise ActionGatewayError(422, "VALIDATION_ERROR", "Thiếu nội dung tin nhắn hoặc renter_id.")
            if "{" in text and "}" in text:
                raise ActionGatewayError(
                    422, "UNFILLED_PLACEHOLDER", "Tin nhắn vẫn còn placeholder chưa điền."
                )
            safe_text = mask_phones_in_text(text)
            return {
                "listing_id": listing_id,
                "listing_title": row["title"],
                "owner_id": row["owner_id"],
                "owner_name": row["owner_name"],
                "renter_id": renter_id,
                "text": safe_text,
            }

        raise ActionGatewayError(400, "UNSUPPORTED_ACTION", f"Hành động không hỗ trợ: {action_type}")

    def block_t3(
        self,
        *,
        action_type: str,
        params: dict[str, Any],
        viewer: Viewer,
        task_id: str,
    ) -> None:
        p_json = canonical_json(params)
        p_hash = sha256_hex(p_json)
        action_id = f"BLK-{uuid.uuid4().hex[:8].upper()}"
        with self._db.transaction(immediate=True) as conn:
            append_audit_in_tx(
                conn,
                user_id=viewer.user_id or "anonymous",
                role=viewer.role,
                task_id=task_id,
                action_id=action_id,
                action_type=action_type,
                risk_tier=RiskTier.T3.value,
                params=params,
                params_hash=p_hash,
                result_status="blocked_t3",
                result_detail="Hành động tài chính/pháp lý (T3) bị chặn tự động, chuyển cho người thật.",
            )
        raise ActionGatewayError(
            403,
            "T3_BLOCKED",
            "Hành động đặt cọc/tài chính-pháp lý (T3) không được phép tự thực thi. Vui lòng trao đổi trực tiếp với chủ nhà và kiểm tra giấy tờ.",
        )

    def propose(
        self,
        *,
        action_type: str,
        params: dict[str, Any],
        session_id: str,
        user_id: str,
        task_id: str,
        plan_id: str | None = None,
        subtask_id: str | None = None,
        supersedes_action_id: str | None = None,
        linked_action_id: str | None = None,
        draft_template: str | None = None,
        viewer: Viewer | None = None,
    ) -> dict[str, Any]:
        if action_type in T3ActionTypes:
            self.block_t3(
                action_type=action_type,
                params=params,
                viewer=viewer or Viewer(role="renter", user_id=user_id),
                task_id=task_id,
            )

        with self._db.transaction(immediate=True) as conn:
            return self._propose_in_tx(
                conn,
                action_type=action_type,
                params=params,
                session_id=session_id,
                user_id=user_id,
                task_id=task_id,
                plan_id=plan_id,
                subtask_id=subtask_id,
                supersedes_action_id=supersedes_action_id,
                linked_action_id=linked_action_id,
                draft_template=draft_template,
            )

    def _propose_in_tx(
        self,
        conn: sqlite3.Connection,
        *,
        action_type: str,
        params: dict[str, Any],
        session_id: str,
        user_id: str,
        task_id: str,
        plan_id: str | None = None,
        subtask_id: str | None = None,
        supersedes_action_id: str | None = None,
        linked_action_id: str | None = None,
        draft_template: str | None = None,
    ) -> dict[str, Any]:
        clean_params = self._validate_t2_params_in_tx(conn, action_type, params)
        p_json = canonical_json(clean_params)
        p_hash = sha256_hex(p_json)
        raw_token = secrets.token_urlsafe(24)  # 192-bit entropy
        t_hash = sha256_hex(raw_token)
        action_id = f"ACT-{uuid.uuid4().hex[:10].upper()}"
        now = clock.now()
        expires_at = (now + timedelta(minutes=ACTION_TOKEN_TTL_MINUTES)).isoformat(timespec="seconds")
        created_at = now.isoformat(timespec="seconds")

        conn.execute(
            """
            INSERT INTO pending_actions(
                id, session_id, plan_id, subtask_id, task_id, user_id,
                action_type, risk_tier, params_json, params_hash, token_hash,
                status, supersedes_action_id, linked_action_id, draft_template,
                expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                action_id,
                session_id,
                plan_id,
                subtask_id,
                task_id,
                user_id,
                action_type,
                RiskTier.T2.value,
                p_json,
                p_hash,
                t_hash,
                supersedes_action_id,
                linked_action_id,
                draft_template,
                expires_at,
                created_at,
            ),
        )

        # Fetch live available slots so the Confirmation Card UI lets the user edit slot inline!
        listing_row = conn.execute(
            "SELECT viewing_slots_json FROM listings WHERE id = ?",
            (clean_params["listing_id"],),
        ).fetchone()
        booked_rows = conn.execute(
            "SELECT slot FROM bookings WHERE listing_id = ?",
            (clean_params["listing_id"],),
        ).fetchall()
        booked_set = {r["slot"] for r in booked_rows}
        all_slots = json.loads(listing_row["viewing_slots_json"]) if listing_row else []
        editable_slots = [s for s in all_slots if s not in booked_set]

        return {
            "action_id": action_id,
            "action_type": action_type,
            "risk_tier": RiskTier.T2.value,
            "status": "pending",
            "params": clean_params,
            "params_hash": p_hash,
            "confirmation_token": raw_token,  # returned ONCE to UI
            "expires_at": expires_at,
            "supersedes_action_id": supersedes_action_id,
            "linked_action_id": linked_action_id,
            "editable_slots": editable_slots,
        }

    def link_actions(self, book_action_id: str, msg_action_id: str) -> None:
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE pending_actions SET linked_action_id = ? WHERE id = ?",
                (msg_action_id, book_action_id),
            )

    def revise(
        self,
        *,
        action_id: str,
        new_params: dict[str, Any],
        viewer: Viewer,
    ) -> dict[str, Any]:
        """
        Modify parameters directly on a confirmation card.
        Old action & token become 'superseded'; a brand-new action & token are issued.
        If editing a book_viewing slot and a linked send_owner_message card is still pending
        with a draft_template, automatically syncs {slot} at 0 LLM tokens and re-issues its token!
        """
        with self._db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM pending_actions WHERE id = ?", (action_id,)
            ).fetchone()
            if not row:
                raise ActionGatewayError(404, "ACTION_NOT_FOUND", "Không tìm thấy thẻ xác nhận.")
            if row["status"] != "pending":
                raise ActionGatewayError(
                    409,
                    "ACTION_NOT_PENDING",
                    f"Thẻ xác nhận đang ở trạng thái '{row['status']}', không thể sửa.",
                )

            old_params = json.loads(row["params_json"])
            merged = {**old_params, **new_params}

            # Mark old action superseded atomically
            cur = conn.execute(
                "UPDATE pending_actions SET status = 'superseded' WHERE id = ? AND status = 'pending'",
                (action_id,),
            )
            if cur.rowcount != 1:
                raise ActionGatewayError(409, "CONFLICT", "Thẻ xác nhận đã bị thay đổi trước đó.")

            new_card = self._propose_in_tx(
                conn,
                action_type=row["action_type"],
                params=merged,
                session_id=row["session_id"],
                user_id=row["user_id"],
                task_id=row["task_id"],
                plan_id=row["plan_id"],
                subtask_id=row["subtask_id"],
                supersedes_action_id=action_id,
                linked_action_id=row["linked_action_id"],
                draft_template=row["draft_template"],
            )

            # 0-token linked draft sync when slot changes on booking card!
            updated_linked: dict[str, Any] | None = None
            if (
                row["action_type"] == "book_viewing"
                and row["linked_action_id"]
                and merged.get("slot") != old_params.get("slot")
            ):
                linked = conn.execute(
                    "SELECT * FROM pending_actions WHERE id = ? AND status = 'pending'",
                    (row["linked_action_id"],),
                ).fetchone()
                if linked and linked["draft_template"]:
                    linked_old_params = json.loads(linked["params_json"])
                    slot_disp = format_slot_vi(merged["slot"])
                    new_text = linked["draft_template"].replace(
                        "{slot}", slot_disp
                    ).replace("{title}", linked_old_params.get("listing_title", ""))
                    conn.execute(
                        "UPDATE pending_actions SET status = 'superseded' WHERE id = ? AND status = 'pending'",
                        (linked["id"],),
                    )
                    updated_linked = self._propose_in_tx(
                        conn,
                        action_type=linked["action_type"],
                        params={**linked_old_params, "text": new_text},
                        session_id=linked["session_id"],
                        user_id=linked["user_id"],
                        task_id=linked["task_id"],
                        plan_id=linked["plan_id"],
                        subtask_id=linked["subtask_id"],
                        supersedes_action_id=linked["id"],
                        draft_template=linked["draft_template"],
                    )
                    conn.execute(
                        "UPDATE pending_actions SET linked_action_id = ? WHERE id = ?",
                        (updated_linked["action_id"], new_card["action_id"]),
                    )
                    new_card["linked_action_id"] = updated_linked["action_id"]

            return {
                "action": new_card,
                "updated_linked_action": updated_linked,
                "notice": "Tham số đã được cập nhật. Token cũ đã huỷ — vui lòng xác nhận lại trên thẻ mới.",
            }

    def confirm(
        self,
        *,
        action_id: str,
        confirmation_token: str,
        params_hash: str,
        viewer: Viewer,
    ) -> dict[str, Any]:
        """
        Atomically verify single-use token + params_hash + role + live preconditions,
        execute ONLY DB-stored params, and write audit_log in the same transaction.
        """
        with self._db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM pending_actions WHERE id = ?", (action_id,)
            ).fetchone()
            if not row:
                raise ActionGatewayError(404, "ACTION_NOT_FOUND", "Không tìm thấy thẻ xác nhận.")

            stored_params = json.loads(row["params_json"])

            if viewer.role != "renter":
                append_audit_in_tx(
                    conn,
                    user_id=viewer.user_id or "anonymous",
                    role=viewer.role,
                    task_id=row["task_id"],
                    action_id=action_id,
                    action_type=row["action_type"],
                    risk_tier=row["risk_tier"],
                    params=stored_params,
                    params_hash=row["params_hash"],
                    result_status="rejected",
                    result_detail=f"Vai '{viewer.role}' không có quyền xác nhận hành động cam kết.",
                )
                raise ActionGatewayError(
                    403,
                    "ROLE_FORBIDDEN",
                    f"Chỉ vai 'renter' mới được xác nhận hành động này (vai hiện tại: '{viewer.role}').",
                )

            if row["status"] == "used":
                raise ActionGatewayError(409, "ALREADY_USED", "Token xác nhận chỉ dùng một lần và đã được sử dụng.")
            if row["status"] == "superseded":
                raise ActionGatewayError(
                    409, "PARAMS_MISMATCH", "Tham số đã bị thay đổi; vui lòng xác nhận bằng thẻ mới."
                )
            if row["status"] in ("cancelled", "expired"):
                raise ActionGatewayError(410, "TOKEN_EXPIRED", "Thẻ xác nhận đã bị huỷ hoặc hết hạn.")

            expires_dt = datetime.fromisoformat(row["expires_at"])
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=VN_TZ)
            if clock.now() > expires_dt:
                conn.execute("UPDATE pending_actions SET status = 'expired' WHERE id = ?", (action_id,))
                raise ActionGatewayError(410, "TOKEN_EXPIRED", "Token xác nhận đã hết hạn (10 phút).")

            if not hmac.compare_digest(sha256_hex(confirmation_token or ""), row["token_hash"]):
                append_audit_in_tx(
                    conn,
                    user_id=viewer.user_id or row["user_id"],
                    role=viewer.role,
                    task_id=row["task_id"],
                    action_id=action_id,
                    action_type=row["action_type"],
                    risk_tier=row["risk_tier"],
                    params=stored_params,
                    params_hash=row["params_hash"],
                    result_status="rejected",
                    result_detail="Token xác nhận không hợp lệ.",
                )
                raise ActionGatewayError(403, "INVALID_TOKEN", "Token xác nhận không đúng.")

            if not hmac.compare_digest(params_hash or "", row["params_hash"]):
                append_audit_in_tx(
                    conn,
                    user_id=viewer.user_id or row["user_id"],
                    role=viewer.role,
                    task_id=row["task_id"],
                    action_id=action_id,
                    action_type=row["action_type"],
                    risk_tier=row["risk_tier"],
                    params=stored_params,
                    params_hash=row["params_hash"],
                    result_status="rejected",
                    result_detail="params_hash không khớp bộ tham số đã chốt.",
                )
                raise ActionGatewayError(
                    409, "PARAMS_MISMATCH", "Bộ tham số không khớp với thẻ đã xác nhận."
                )

            # Re-validate live preconditions inside transaction (active listing, slot unbooked)
            self._validate_t2_params_in_tx(conn, row["action_type"], stored_params)

            # Atomic single-use transition
            now_iso = clock.now_iso()
            cur = conn.execute(
                "UPDATE pending_actions SET status = 'used', used_at = ? WHERE id = ? AND status = 'pending'",
                (now_iso, action_id),
            )
            if cur.rowcount != 1:
                raise ActionGatewayError(409, "ALREADY_USED", "Token xác nhận đã được dùng.")

            # Execute ONLY using DB-stored params
            if row["action_type"] == "book_viewing":
                exec_res = _execute_book_viewing_in_tx(
                    conn, action_id=action_id, params=stored_params
                )
                detail = f"Đã đặt lịch xem {stored_params['listing_id']} lúc {stored_params['slot']}"
            else:
                exec_res = _execute_send_owner_message_in_tx(
                    conn, action_id=action_id, params=stored_params
                )
                detail = f"Đã gửi tin nhắn tới chủ nhà {stored_params['owner_id']} cho căn {stored_params['listing_id']}"

            audit_id = append_audit_in_tx(
                conn,
                user_id=viewer.user_id or row["user_id"],
                role=viewer.role,
                task_id=row["task_id"],
                action_id=action_id,
                action_type=row["action_type"],
                risk_tier=row["risk_tier"],
                params=stored_params,
                params_hash=row["params_hash"],
                result_status="executed",
                result_detail=detail,
            )

            # Update plan subtask status if linked
            if row["plan_id"] and row["subtask_id"]:
                conn.execute(
                    "UPDATE subtasks SET status = 'done', finished_at = ? WHERE plan_id = ? AND id = ?",
                    (now_iso, row["plan_id"], row["subtask_id"]),
                )

            # Record contacted listing_id in durable user_memory within same atomic transaction
            renter_id = stored_params.get("renter_id") or row["user_id"]
            lid_contacted = stored_params.get("listing_id")
            if renter_id and lid_contacted:
                um_row = conn.execute(
                    "SELECT contacted_ids_json FROM user_memory WHERE user_id = ?",
                    (renter_id,),
                ).fetchone()
                if um_row:
                    c_ids = json.loads(um_row["contacted_ids_json"] or "[]")
                    if lid_contacted not in c_ids:
                        c_ids.append(lid_contacted)
                        conn.execute(
                            "UPDATE user_memory SET contacted_ids_json = ?, updated_at = ? WHERE user_id = ?",
                            (json.dumps(c_ids, ensure_ascii=False), now_iso, renter_id),
                        )

            return {
                "status": "executed",
                "action_id": action_id,
                "action_type": row["action_type"],
                "params": stored_params,
                "result": exec_res,
                "audit_id": audit_id,
            }

    def cancel(self, *, action_id: str) -> dict[str, Any]:
        with self._db.transaction(immediate=True) as conn:
            cur = conn.execute(
                "UPDATE pending_actions SET status = 'cancelled' WHERE id = ? AND status = 'pending'",
                (action_id,),
            )
            if cur.rowcount == 0:
                raise ActionGatewayError(404, "ACTION_NOT_FOUND", "Không tìm thấy thẻ đang chờ.")
        return {"action_id": action_id, "status": "cancelled"}

    def list_bookings_and_outbox(self, *, user_id: str | None = None) -> dict[str, list[dict[str, Any]]]:
        with self._db.read() as conn:
            if user_id:
                bookings = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM bookings WHERE renter_id = ? ORDER BY created_at DESC",
                        (user_id,),
                    ).fetchall()
                ]
                outbox = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM outbox WHERE renter_id = ? ORDER BY sent_at DESC",
                        (user_id,),
                    ).fetchall()
                ]
            else:
                bookings = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM bookings ORDER BY created_at DESC").fetchall()
                ]
                outbox = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM outbox ORDER BY sent_at DESC").fetchall()
                ]
        return {"bookings": bookings, "outbox": outbox}

    def get_booked_slots_map(self) -> dict[str, set[str]]:
        with self._db.read() as conn:
            rows = conn.execute("SELECT listing_id, slot FROM bookings").fetchall()
        out: dict[str, set[str]] = {}
        for r in rows:
            out.setdefault(r["listing_id"], set()).add(r["slot"])
        return out


action_gateway = ActionGateway()
