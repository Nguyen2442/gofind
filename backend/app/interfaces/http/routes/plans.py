from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.infrastructure.llm.meter import token_meter
from app.infrastructure.persistence.plan_store import plan_store

router = APIRouter(prefix="/api", tags=["plans-and-logs"])


@router.get("/plans")
def get_plans() -> dict[str, Any]:
    return {"plans": plan_store.list_plans()}


@router.get("/plans/{plan_id}")
def get_plan(plan_id: str) -> dict[str, Any]:
    plan = plan_store.get_plan(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Không tìm thấy kế hoạch.")
    return plan


@router.get("/logs/calls")
def get_calls(task_id: str | None = None) -> dict[str, Any]:
    return {
        "calls": token_meter.list_calls(task_id=task_id),
        "totals": token_meter.get_task_totals(task_id) if task_id else None,
    }


@router.get("/logs/export")
def export_logs(run_id: str | None = None) -> dict[str, Any]:
    return token_meter.export_evaluation_log(run_id=run_id)
