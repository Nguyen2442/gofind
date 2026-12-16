from __future__ import annotations

import pytest

from app.infrastructure.llm.gateway import LLMGateway
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.llm.meter import TokenMeter
from app.infrastructure.llm.providers import ProviderResult


class FakeLiveProvider:
    def __init__(self, responses: list[ProviderResult]) -> None:
        self.responses = list(responses)
        self.http_calls = 0

    def reset_capabilities(self) -> None:
        pass

    async def chat_completion(self, **kwargs) -> ProviderResult:
        self.http_calls += 1
        return self.responses.pop(0)


@pytest.mark.asyncio
async def test_token_meter_exact_accounting_and_retry_link(temp_db):
    key_vault.configure(base_url="https://api.example.com/v1", model="test-model", api_key="sk-test-1234567890")
    try:
        meter = TokenMeter(temp_db)
        fake = FakeLiveProvider(
            [
                # Attempt 1: malformed JSON -> triggers retry
                ProviderResult(
                    content="NOT JSON",
                    input_tokens=200,
                    cached_input_tokens=50,
                    output_tokens=20,
                    usage_source="provider",
                    latency_ms=400,
                    model="test-model",
                    provider_host="api.example.com",
                ),
                # Attempt 2: valid JSON (provider omitted usage -> estimated)
                ProviderResult(
                    content='{"i":["search"],"s":{},"u":[],"n":[],"r":[],"m":null}',
                    input_tokens=240,
                    cached_input_tokens=80,
                    output_tokens=60,
                    usage_source="estimated",
                    latency_ms=500,
                    model="test-model",
                    provider_host="api.example.com",
                ),
            ]
        )
        gw = LLMGateway(database=temp_db, meter=meter, live_provider=fake)
        res = await gw.call_json(
            agent="nlu",
            purpose="understand",
            messages=[{"role": "system", "content": "sys"}, {"role": "user", "content": "hello"}],
            max_tokens=150,
            task_id="T_METER",
            turn=1,
            subtask_id="S1",
            max_retries=1,
            use_cache=False,
        )
        assert res["data"]["i"] == ["search"]

        # EXACT 1-to-1 match between HTTP calls and logged calls
        calls = meter.list_calls(task_id="T_METER")
        assert fake.http_calls == 2
        assert len(calls) == 2
        assert calls[0]["retry_of"] is None
        assert calls[0]["cached_input_tokens"] == 50
        assert calls[0]["usage_source"] == "provider"
        assert calls[1]["retry_of"] == calls[0]["call_id"]
        assert calls[1]["purpose"] == "retry"
        assert calls[1]["usage_source"] == "estimated"

        # Export log matches exact required evaluation schema
        exported = meter.export_evaluation_log()
        for k in ("run_id", "model", "provider_host", "tasks"):
            assert k in exported
        t_rec = next(t for t in exported["tasks"] if t["task_id"] == "T_METER")
        assert t_rec["totals"]["calls"] == 2
        assert t_rec["totals"]["input_tokens"] == 440
        assert t_rec["totals"]["output_tokens"] == 80
        assert t_rec["totals"]["total_tokens"] == 520
        for c in t_rec["calls"]:
            for req_field in (
                "call_id", "turn", "agent", "subtask_id", "purpose",
                "input_tokens", "cached_input_tokens", "output_tokens",
                "usage_source", "retry_of", "latency_ms",
            ):
                assert req_field in c
    finally:
        key_vault.clear_key()
