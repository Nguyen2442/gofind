from __future__ import annotations

import json
import threading
from typing import Any

from app.infrastructure.clock import clock
from app.domain.security.masking import scrub_phones_in_obj
from app.infrastructure.persistence.db import Database, db as default_db
from app.infrastructure.llm.keyvault import key_vault, sanitize_secret_text


class TokenMeter:
    """
    Single source of truth for EVERY LLM invocation.
    Guarantees zero missed calls and produces the exact evaluation log JSON schema.
    """

    def __init__(self, database: Database | None = None) -> None:
        self._db = database or default_db
        self._seq_lock = threading.Lock()

    def _next_call_id(self, conn) -> str:
        row = conn.execute("SELECT COUNT(*) as c FROM llm_calls").fetchone()
        idx = (int(row["c"]) if row else 0) + 1
        return f"c{idx}"

    def record(
        self,
        *,
        task_id: str,
        session_id: str | None,
        turn: int,
        agent: str,
        subtask_id: str | None,
        purpose: str,
        model: str,
        provider_host: str,
        input_tokens: int,
        cached_input_tokens: int,
        output_tokens: int,
        usage_source: str,
        retry_of: str | None,
        latency_ms: int,
        prompt_chars: int = 0,
        context_items: int = 0,
        plan_id: str | None = None,
    ) -> str:
        run_id = self._db.get_state("active_run_id", f"{clock.now().strftime('%Y-%m-%d')}-01")
        now_iso = clock.now_iso()
        with self._seq_lock:
            with self._db.transaction(immediate=True) as conn:
                call_id = self._next_call_id(conn)
                conn.execute(
                    """
                    INSERT INTO llm_calls(
                        call_id, run_id, task_id, session_id, turn, agent, subtask_id,
                        purpose, model, provider_host, input_tokens, cached_input_tokens,
                        output_tokens, usage_source, retry_of, latency_ms,
                        prompt_chars, context_items, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        call_id,
                        run_id,
                        task_id,
                        session_id,
                        turn,
                        agent,
                        subtask_id,
                        purpose,
                        model,
                        provider_host,
                        int(input_tokens),
                        int(cached_input_tokens),
                        int(output_tokens),
                        usage_source,
                        retry_of,
                        int(latency_ms),
                        int(prompt_chars),
                        int(context_items),
                        now_iso,
                    ),
                )
                if plan_id and subtask_id:
                    conn.execute(
                        "UPDATE subtasks SET tokens_used = tokens_used + ? WHERE plan_id = ? AND id = ?",
                        (int(input_tokens) + int(output_tokens), plan_id, subtask_id),
                    )
                return call_id

    def get_plan_usage(self, plan_id: str) -> dict[str, int]:
        with self._db.read() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(tokens_used), 0) as total FROM subtasks WHERE plan_id = ?",
                (plan_id,),
            ).fetchone()
            return {"total_tokens": int(row["total"]) if row else 0}

    def get_task_totals(self, task_id: str) -> dict[str, int]:
        with self._db.read() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) as calls,
                    COALESCE(SUM(input_tokens), 0) as in_tok,
                    COALESCE(SUM(cached_input_tokens), 0) as cached_tok,
                    COALESCE(SUM(output_tokens), 0) as out_tok
                FROM llm_calls WHERE task_id = ?
                """,
                (task_id,),
            ).fetchone()
        in_tok = int(row["in_tok"]) if row else 0
        out_tok = int(row["out_tok"]) if row else 0
        return {
            "calls": int(row["calls"]) if row else 0,
            "input_tokens": in_tok,
            "cached_input_tokens": int(row["cached_tok"]) if row else 0,
            "output_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
        }

    def list_calls(self, task_id: str | None = None) -> list[dict[str, Any]]:
        with self._db.read() as conn:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM llm_calls WHERE task_id = ? ORDER BY created_at ASC, rowid ASC",
                    (task_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM llm_calls ORDER BY created_at ASC, rowid ASC"
                ).fetchall()
        return [dict(r) for r in rows]

    def export_evaluation_log(self, run_id: str | None = None) -> dict[str, Any]:
        """
        Export strictly compliant evaluation JSON matching debai_gofind.txt lines 140-171.
        Runs final secret & phone scrubber before returning.
        """
        active_run = run_id or self._db.get_state(
            "active_run_id", f"{clock.now().strftime('%Y-%m-%d')}-01"
        )
        with self._db.read() as conn:
            call_rows = conn.execute(
                "SELECT * FROM llm_calls ORDER BY rowid ASC"
            ).fetchall()
            plan_rows = conn.execute(
                "SELECT * FROM plans ORDER BY created_at ASC"
            ).fetchall()
            subtask_rows = conn.execute(
                "SELECT * FROM subtasks ORDER BY plan_id, id"
            ).fetchall()

        subtasks_by_plan: dict[str, list[dict[str, Any]]] = {}
        for sr in subtask_rows:
            subtasks_by_plan.setdefault(sr["plan_id"], []).append(
                {
                    "id": sr["id"],
                    "status": sr["status"],
                    "tokens_used": int(sr["tokens_used"]),
                    "token_budget": int(sr["token_budget"]),
                }
            )

        plans_by_task: dict[str, list[dict[str, Any]]] = {}
        for pr in plan_rows:
            plans_by_task.setdefault(pr["task_id"], []).append(dict(pr))

        calls_by_task: dict[str, list[dict[str, Any]]] = {}
        task_order: list[str] = []
        for cr in call_rows:
            tid = cr["task_id"]
            if tid not in task_order:
                task_order.append(tid)
            calls_by_task.setdefault(tid, []).append(dict(cr))
        for tid in plans_by_task:
            if tid not in task_order:
                task_order.append(tid)

        # Determine top-level model & provider_host
        last_model = key_vault.get_public_status().get("model") or "mock-deterministic"
        last_host = key_vault.provider_host()
        if call_rows:
            last_model = call_rows[-1]["model"]
            last_host = call_rows[-1]["provider_host"]

        tasks_out: list[dict[str, Any]] = []
        for tid in task_order:
            t_calls = calls_by_task.get(tid, [])
            t_plans = plans_by_task.get(tid, [])
            latest_plan = t_plans[-1] if t_plans else None
            plan_obj = json.loads(latest_plan["plan_json"]) if latest_plan else None
            plan_subtasks = subtasks_by_plan.get(latest_plan["plan_id"], []) if latest_plan else []
            duration_ms = (
                int(latest_plan["duration_ms"])
                if latest_plan and latest_plan["duration_ms"]
                else sum(int(c["latency_ms"]) for c in t_calls)
            )

            formatted_calls = [
                {
                    "call_id": c["call_id"],
                    "turn": int(c["turn"]),
                    "agent": c["agent"],
                    "subtask_id": c["subtask_id"],
                    "purpose": c["purpose"],
                    "input_tokens": int(c["input_tokens"]),
                    "cached_input_tokens": int(c["cached_input_tokens"]),
                    "output_tokens": int(c["output_tokens"]),
                    "usage_source": c["usage_source"],
                    "retry_of": c["retry_of"],
                    "latency_ms": int(c["latency_ms"]),
                    "prompt_chars": int(c["prompt_chars"]),
                    "context_items": int(c["context_items"]),
                }
                for c in t_calls
            ]

            in_sum = sum(c["input_tokens"] for c in formatted_calls)
            cached_sum = sum(c["cached_input_tokens"] for c in formatted_calls)
            out_sum = sum(c["output_tokens"] for c in formatted_calls)

            tasks_out.append(
                {
                    "task_id": tid,
                    "duration_ms": duration_ms,
                    "plan": plan_obj if plan_obj is not None else {"note": "FastPath không cần lập kế hoạch nhiều bước"},
                    "subtasks": plan_subtasks,
                    "calls": formatted_calls,
                    "totals": {
                        "calls": len(formatted_calls),
                        "input_tokens": in_sum,
                        "cached_input_tokens": cached_sum,
                        "output_tokens": out_sum,
                        "total_tokens": in_sum + out_sum,
                    },
                }
            )

        payload = {
            "run_id": active_run,
            "model": last_model,
            "provider_host": last_host,
            "tasks": tasks_out,
        }
        # Final defense-in-depth scrub: NEVER leak phone numbers or API key in exported log!
        scrubbed = scrub_phones_in_obj(payload)
        raw_str = sanitize_secret_text(json.dumps(scrubbed, ensure_ascii=False))
        return json.loads(raw_str)


token_meter = TokenMeter()
