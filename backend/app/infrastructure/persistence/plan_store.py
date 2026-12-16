from __future__ import annotations

import json
from typing import Any

from app.infrastructure.clock import clock
from app.infrastructure.persistence.db import Database, db as default_db


class PlanStore:
    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db

    def create_plan(self, plan: dict[str, Any], *, session_id: str) -> None:
        now_iso = clock.now_iso()
        with self._db.transaction(immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO plans(
                    plan_id, task_id, session_id, brief_version, status,
                    plan_json, replan_log_json, created_at, updated_at, duration_ms
                ) VALUES (?, ?, ?, ?, 'running', ?, '[]', ?, ?, 0)
                """,
                (
                    plan["plan_id"],
                    plan["task_id"],
                    session_id,
                    plan["brief_version"],
                    json.dumps(plan, ensure_ascii=False),
                    now_iso,
                    now_iso,
                ),
            )
            for s in plan["subtasks"]:
                tb = int(s["budget"]["input_tokens"]) + int(s["budget"]["output_tokens"])
                conn.execute(
                    """
                    INSERT INTO subtasks(plan_id, id, status, tokens_used, token_budget)
                    VALUES (?, ?, 'pending', 0, ?)
                    """,
                    (plan["plan_id"], s["id"], tb),
                )

    def update_subtask(
        self,
        plan_id: str,
        subtask_id: str,
        *,
        status: str,
        output: Any = None,
        error_text: str | None = None,
        started: bool = False,
        finished: bool = False,
    ) -> None:
        now_iso = clock.now_iso()
        with self._db.transaction(immediate=True) as conn:
            sets = ["status = ?"]
            vals: list[Any] = [status]
            if output is not None:
                sets.append("output_json = ?")
                vals.append(json.dumps(output, ensure_ascii=False, default=str))
            if error_text is not None:
                sets.append("error_text = ?")
                vals.append(error_text)
            if started:
                sets.append("started_at = ?")
                vals.append(now_iso)
            if finished:
                sets.append("finished_at = ?")
                vals.append(now_iso)
            vals.extend([plan_id, subtask_id])
            conn.execute(
                f"UPDATE subtasks SET {', '.join(sets)} WHERE plan_id = ? AND id = ?",
                tuple(vals),
            )

    def update_plan_status(
        self,
        plan_id: str,
        *,
        status: str,
        duration_ms: int | None = None,
        replan_events: list[dict[str, Any]] | None = None,
    ) -> None:
        now_iso = clock.now_iso()
        with self._db.transaction(immediate=True) as conn:
            sets = ["status = ?", "updated_at = ?"]
            vals: list[Any] = [status, now_iso]
            if duration_ms is not None:
                sets.append("duration_ms = ?")
                vals.append(int(duration_ms))
            if replan_events is not None:
                sets.append("replan_log_json = ?")
                vals.append(json.dumps(replan_events, ensure_ascii=False))
            vals.append(plan_id)
            conn.execute(f"UPDATE plans SET {', '.join(sets)} WHERE plan_id = ?", tuple(vals))

    def get_plan(self, plan_id: str) -> dict[str, Any] | None:
        with self._db.read() as conn:
            pr = conn.execute("SELECT * FROM plans WHERE plan_id = ?", (plan_id,)).fetchone()
            if not pr:
                return None
            subs = conn.execute(
                "SELECT * FROM subtasks WHERE plan_id = ? ORDER BY rowid ASC", (plan_id,)
            ).fetchall()
        plan_obj = json.loads(pr["plan_json"])
        subtask_states = [
            {
                "id": s["id"],
                "status": s["status"],
                "tokens_used": int(s["tokens_used"]),
                "token_budget": int(s["token_budget"]),
                "output": json.loads(s["output_json"]) if s["output_json"] else None,
                "error_text": s["error_text"],
            }
            for s in subs
        ]
        total_budget = int(plan_obj["total_budget"]["input_tokens"]) + int(
            plan_obj["total_budget"]["output_tokens"]
        )
        total_used = sum(s["tokens_used"] for s in subtask_states)
        return {
            "plan_id": pr["plan_id"],
            "task_id": pr["task_id"],
            "session_id": pr["session_id"],
            "brief_version": pr["brief_version"],
            "status": pr["status"],
            "duration_ms": int(pr["duration_ms"]),
            "tokens_used": total_used,
            "token_budget": total_budget,
            "replan_log": json.loads(pr["replan_log_json"]),
            "plan": plan_obj,
            "subtasks": subtask_states,
            "created_at": pr["created_at"],
            "updated_at": pr["updated_at"],
        }

    def list_plans(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._db.read() as conn:
            rows = conn.execute(
                "SELECT plan_id FROM plans ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in rows:
            p = self.get_plan(r["plan_id"])
            if p:
                out.append(p)
        return out


plan_store = PlanStore()
