from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from typing import Any

from app.domain.security.masking import contains_unmasked_phone, mask_phones_in_text
from app.infrastructure.persistence.db import Database, db as default_db
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.llm.meter import TokenMeter, token_meter as default_meter
from app.infrastructure.llm.providers import (
    MockProvider,
    OpenAICompatProvider,
    extract_json_object,
    mock_provider as default_mock,
    openai_compat_provider as default_live,
)


class BudgetExceededError(Exception):
    pass


class LLMGateway:
    """
    SINGLE AUTHORITATIVE GATEWAY for all LLM calls in the application.
    Enforces:
    1. Outbound phone-number scrubbing (model NEVER sees full phone numbers).
    2. Application-level cache keyed by (model, agent, payload hash).
    3. 100% accurate TokenMeter recording for EVERY call including retries.
    4. Smart JSON extraction & adaptive retry on truncated/malformed JSON.
    """

    def __init__(
        self,
        *,
        database: Database | None = None,
        meter: TokenMeter | None = None,
        live_provider: OpenAICompatProvider | None = None,
        mock_provider: MockProvider | None = None,
        max_cache_entries: int = 256,
    ) -> None:
        self._db = database or default_db
        self._meter = meter or default_meter
        self._live = live_provider or default_live
        self._mock = mock_provider or default_mock
        self._max_cache_entries = max(16, int(max_cache_entries))
        self._cache: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def clear_cache(self) -> None:
        self._cache.clear()
        self._live.reset_capabilities()

    def _scrub_messages(self, messages: list[dict[str, str]]) -> list[dict[str, str]]:
        """Defense-in-depth: scrub any accidental VN phone numbers before sending to provider."""
        safe: list[dict[str, str]] = []
        for m in messages:
            content = m.get("content", "")
            if contains_unmasked_phone(content):
                content = mask_phones_in_text(content)
            safe.append({"role": m["role"], "content": content})
        return safe

    async def call_json(
        self,
        *,
        agent: str,
        purpose: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float = 0.0,
        task_id: str | None = None,
        session_id: str | None = None,
        turn: int = 1,
        plan_id: str | None = None,
        subtask_id: str | None = None,
        context_items: int = 0,
        max_retries: int = 1,
        use_cache: bool = True,
        validator: Any = None,
        model_override: str | None = None,
        timeout_sec: float = 20.0,
    ) -> dict[str, Any]:
        safe_messages = self._scrub_messages(messages)
        active_task_id = task_id or self._db.get_state("active_task_id", "T1")
        is_live = key_vault.is_live()
        provider = self._live if is_live else self._mock
        pub_status = key_vault.get_public_status()
        primary_model = str(pub_status.get("model") or "")
        secondary_model = str(pub_status.get("secondary_model") or "").strip() or None

        # 2-tier model routing: route 'composer' to secondary_model when configured in live mode
        effective_override = model_override
        using_auto_secondary = False
        if effective_override is None and is_live and agent == "composer" and secondary_model:
            effective_override = secondary_model
            using_auto_secondary = True

        active_model = effective_override or primary_model or "mock-deterministic"

        # App-level cache key includes model & mode so switching models never serves stale cache
        cache_key = hashlib.sha256(
            json.dumps(
                {"m": active_model, "live": is_live, "a": agent, "msgs": safe_messages},
                sort_keys=True,
                ensure_ascii=False,
            ).encode("utf-8")
        ).hexdigest()

        if use_cache and cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return {
                "data": self._cache[cache_key],
                "cache_hit": True,
                "call_ids": [],
                "tokens_used": 0,
                "input_tokens": 0,
                "cached_input_tokens": 0,
                "output_tokens": 0,
            }

        prompt_chars = sum(len(m["content"]) for m in safe_messages)
        attempt = 0
        retry_of: str | None = None
        cur_messages = list(safe_messages)
        cur_max_tokens = max_tokens
        cur_override = effective_override
        call_ids: list[str] = []
        total_in = 0
        total_cached = 0
        total_out = 0
        last_err: Exception | None = None

        while attempt <= max_retries:
            try:
                res = await provider.chat_completion(
                    messages=cur_messages,
                    max_tokens=cur_max_tokens,
                    temperature=temperature,
                    json_mode=True,
                    model_override=cur_override,
                    timeout_sec=timeout_sec,
                )
            except Exception:
                if using_auto_secondary and cur_override is not None and primary_model:
                    # Seamless fallback to primary model if secondary_model is unavailable
                    cur_override = None
                    using_auto_secondary = False
                    res = await provider.chat_completion(
                        messages=cur_messages,
                        max_tokens=cur_max_tokens,
                        temperature=temperature,
                        json_mode=True,
                        model_override=None,
                        timeout_sec=timeout_sec,
                    )
                else:
                    raise
            call_id = self._meter.record(
                task_id=active_task_id,
                session_id=session_id,
                turn=turn,
                agent=agent,
                subtask_id=subtask_id,
                purpose="retry" if attempt > 0 else purpose,
                model=res.model,
                provider_host=res.provider_host,
                input_tokens=res.input_tokens,
                cached_input_tokens=res.cached_input_tokens,
                output_tokens=res.output_tokens,
                usage_source=res.usage_source,
                retry_of=retry_of,
                latency_ms=res.latency_ms,
                prompt_chars=prompt_chars,
                context_items=context_items,
                plan_id=plan_id,
            )
            call_ids.append(call_id)
            total_in += res.input_tokens
            total_cached += res.cached_input_tokens
            total_out += res.output_tokens

            try:
                parsed = extract_json_object(res.content)
                if validator is not None:
                    err_msg = validator(parsed)
                    if err_msg:
                        raise ValueError(err_msg)
                if use_cache:
                    self._cache[cache_key] = parsed
                    self._cache.move_to_end(cache_key)
                    while len(self._cache) > self._max_cache_entries:
                        self._cache.popitem(last=False)
                return {
                    "data": parsed,
                    "cache_hit": False,
                    "call_ids": call_ids,
                    "tokens_used": total_in + total_out,
                    "input_tokens": total_in,
                    "cached_input_tokens": total_cached,
                    "output_tokens": total_out,
                }
            except Exception as exc:
                last_err = exc
                retry_of = call_id
                attempt += 1
                if attempt > max_retries:
                    break
                # Adaptive headroom (handles truncated JSON or thinking models that exhausted max_tokens)
                if res.finish_reason == "length":
                    cur_max_tokens = max(int(cur_max_tokens * 3), 1024)
                else:
                    cur_max_tokens = max(int(cur_max_tokens * 1.6), cur_max_tokens + 120)
                cur_messages = list(safe_messages) + [
                    {
                        "role": "user",
                        "content": f"Fix output ({str(exc)[:100]}). Return ONLY valid minified JSON matching schema.",
                    }
                ]

        raise ValueError(f"LLM JSON validation failed after {attempt} attempt(s): {last_err}")

    async def test_connection(self) -> dict[str, Any]:
        """
        Test live provider connection:
        1. Prefer GET /models (0 tokens).
        2. Fallback to minimal chat (max_tokens=16) and log under task_id='SETTINGS'.
        """
        if not key_vault.is_live():
            return {
                "ok": True,
                "mode": "mock",
                "method": "mock",
                "latency_ms": 1,
                "models": ["mock-deterministic"],
                "message": "Chưa có API Key — đang chạy chế độ Mock.",
            }
        import time

        t0 = time.perf_counter()
        try:
            models = await self._live.list_models(timeout_sec=10.0)
            ms = int((time.perf_counter() - t0) * 1000)
            return {
                "ok": True,
                "mode": "live",
                "method": "GET /models (0 tokens)",
                "latency_ms": ms,
                "models": models[:60],
                "message": f"Kết nối thành công tới {key_vault.provider_host()} ({len(models)} models).",
            }
        except Exception as models_err:
            # Fallback to minimal chat call, strictly logged to TokenMeter!
            try:
                res = await self._live.chat_completion(
                    messages=[{"role": "user", "content": "Reply OK"}],
                    max_tokens=16,
                    temperature=0.0,
                    json_mode=False,
                    timeout_sec=15.0,
                )
                self._meter.record(
                    task_id="SETTINGS",
                    session_id=None,
                    turn=0,
                    agent="settings",
                    subtask_id=None,
                    purpose="connection_test",
                    model=res.model,
                    provider_host=res.provider_host,
                    input_tokens=res.input_tokens,
                    cached_input_tokens=res.cached_input_tokens,
                    output_tokens=res.output_tokens,
                    usage_source=res.usage_source,
                    retry_of=None,
                    latency_ms=res.latency_ms,
                    prompt_chars=8,
                    context_items=0,
                )
                return {
                    "ok": True,
                    "mode": "live",
                    "method": "chat fallback (logged)",
                    "latency_ms": res.latency_ms,
                    "models": [],
                    "message": f"Kết nối thành công tới {res.provider_host} (model {res.model}).",
                }
            except Exception as chat_err:
                from app.infrastructure.llm.keyvault import sanitize_secret_text

                return {
                    "ok": False,
                    "mode": "live",
                    "method": "failed",
                    "latency_ms": int((time.perf_counter() - t0) * 1000),
                    "models": [],
                    "message": sanitize_secret_text(f"Lỗi kết nối: {chat_err} (models: {models_err})"),
                }


llm_gateway = LLMGateway()
