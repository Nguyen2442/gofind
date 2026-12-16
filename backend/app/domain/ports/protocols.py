from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Protocol, runtime_checkable

from app.domain.models.brief import UserMemoryRecord
from app.domain.models.session import SessionState
from app.domain.models.viewer import Viewer


@runtime_checkable
class ClockPort(Protocol):
    """Time abstraction allowing deterministic Vietnamese timezone testing."""

    def now(self) -> datetime: ...
    def now_iso(self) -> str: ...
    def is_overridden(self) -> bool: ...
    def set_override(self, iso_dt: str | None) -> datetime | None: ...


@runtime_checkable
class ListingRepositoryPort(Protocol):
    """Data-access boundary enforcing mandatory role-based phone masking."""

    def list_all(
        self, viewer: Viewer, *, only_active: bool = False, only_canonical: bool = False
    ) -> list[dict[str, Any]]: ...

    def get_by_id(self, listing_id: str, viewer: Viewer) -> dict[str, Any] | None: ...
    def get_distinct_areas(self, *, only_active: bool = True) -> list[str]: ...
    def list_places(self) -> list[dict[str, Any]]: ...
    def get_sanitized_description_for_model(self, listing_id: str) -> str: ...
    def count_listings(self) -> int: ...


@runtime_checkable
class BriefRepositoryPort(Protocol):
    """Durable long-term user memory store surviving new sessions."""

    def get_or_create(self, user_id: str) -> UserMemoryRecord: ...
    def save(self, rec: UserMemoryRecord) -> None: ...
    def clear_brief(self, user_id: str) -> UserMemoryRecord: ...


@runtime_checkable
class SessionRepositoryPort(Protocol):
    """Short-term per-session state & redacted message store."""

    def create(self, user_id: str, session_id: str | None = None) -> SessionState: ...
    def get_or_create(self, session_id: str | None, user_id: str) -> SessionState: ...
    def save(self, state: SessionState) -> None: ...
    def append_message(
        self,
        *,
        session_id: str,
        turn: int,
        role: str,
        text_redacted: str,
        payload: dict[str, Any] | None = None,
    ) -> None: ...
    def list_messages(self, session_id: str) -> list[dict[str, Any]]: ...


@runtime_checkable
class PlanRepositoryPort(Protocol):
    """Persistence boundary for multi-step DAG plans and subtask telemetry."""

    def create_plan(self, plan: dict[str, Any], *, session_id: str) -> None: ...
    def update_subtask(
        self,
        plan_id: str,
        subtask_id: str,
        *,
        status: str,
        output: Any | None = None,
        error: str | None = None,
        started: bool = False,
        finished: bool = False,
    ) -> None: ...
    def update_plan_status(
        self,
        plan_id: str,
        *,
        status: str,
        replan_log: list[dict[str, Any]] | None = None,
        duration_ms: int | None = None,
    ) -> None: ...
    def get_plan(self, plan_id: str) -> dict[str, Any] | None: ...
    def list_plans(self, *, limit: int = 30) -> list[dict[str, Any]]: ...


@runtime_checkable
class ActionGatewayPort(Protocol):
    """Sole T2/T3 confirmation & execution boundary."""

    def get_booked_slots_map(self) -> dict[str, set[str]]: ...
    def propose(self, **kwargs: Any) -> dict[str, Any]: ...
    def link_actions(self, action_id_a: str, action_id_b: str) -> None: ...
    def block_t3(
        self, *, action_type: str, params: dict[str, Any], viewer: Viewer, task_id: str
    ) -> None: ...


@runtime_checkable
class LLMGatewayPort(Protocol):
    """Single metered, cached, phone-scrubbed LLM invocation gateway."""

    async def call_json(
        self,
        *,
        agent: str,
        purpose: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float = 0.0,
        task_id: str = "T1",
        session_id: str | None = None,
        turn: int = 1,
        plan_id: str | None = None,
        subtask_id: str | None = None,
        context_items: int = 1,
        use_cache: bool = True,
        max_retries: int = 1,
        validator: Callable[[dict[str, Any]], str | None] | None = None,
    ) -> dict[str, Any]: ...
    def clear_cache(self) -> None: ...
    async def test_connection(self) -> dict[str, Any]: ...
