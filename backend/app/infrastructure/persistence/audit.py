from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from app.infrastructure.clock import clock
from app.domain.security.masking import scrub_phones_in_obj
from app.infrastructure.persistence.db import Database, db as default_db


def append_audit_in_tx(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    role: str,
    task_id: str,
    action_id: str,
    action_type: str,
    risk_tier: str,
    params: dict[str, Any],
    params_hash: str,
    result_status: str,
    result_detail: str,
) -> str:
    audit_id = f"AUD-{uuid.uuid4().hex[:10].upper()}"
    masked_params = scrub_phones_in_obj(params)
    conn.execute(
        """
        INSERT INTO audit_log(
            id, at, user_id, role, task_id, action_id, action_type,
            risk_tier, params_masked_json, params_hash, result_status, result_detail
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            audit_id,
            clock.now_iso(),
            user_id,
            role,
            task_id,
            action_id,
            action_type,
            risk_tier,
            json.dumps(masked_params, ensure_ascii=False, sort_keys=True),
            params_hash,
            result_status,
            result_detail,
        ),
    )
    return audit_id


def list_audit_logs(database: Database | None = None, limit: int = 100) -> list[dict[str, Any]]:
    target_db = database or default_db
    with target_db.read() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY at DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [
        {
            "id": r["id"],
            "at": r["at"],
            "user_id": r["user_id"],
            "role": r["role"],
            "task_id": r["task_id"],
            "action_id": r["action_id"],
            "action_type": r["action_type"],
            "risk_tier": r["risk_tier"],
            "params": json.loads(r["params_masked_json"]),
            "params_hash": r["params_hash"],
            "result_status": r["result_status"],
            "result_detail": r["result_detail"],
        }
        for r in rows
    ]
