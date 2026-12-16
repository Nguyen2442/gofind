from __future__ import annotations

import json

import httpx
import pytest

from app.infrastructure.llm.gateway import LLMGateway
from app.infrastructure.llm.keyvault import key_vault
from app.infrastructure.llm.meter import TokenMeter
from app.infrastructure.llm.providers import OpenAICompatProvider, ProviderResult, extract_json_object


def test_extract_json_object_strips_fences_preambles_and_trailing_commas():
    assert extract_json_object('```json\n{"a": 1, "b": [1, 2,],}\n```') == {"a": 1, "b": [1, 2]}
    assert extract_json_object('Here is your JSON:\n{"ok": true}\nThanks!') == {"ok": True}
    with pytest.raises(ValueError):
        extract_json_object("")
    with pytest.raises(ValueError):
        extract_json_object("[1, 2, 3]")


@pytest.mark.asyncio
async def test_provider_caches_json_object_unsupported_and_reads_anthropic_usage(monkeypatch):
    key_vault.configure(
        base_url="https://proxy.example.com/v1",
        model="custom-model",
        api_key="sk-test-proxy-1234567890",
    )
    sent_payloads: list[dict] = []

    async def _fake_post(self, url, **kwargs):
        payload = kwargs.get("json", {})
        sent_payloads.append(dict(payload))
        # First call rejects response_format -> 400
        if "response_format" in payload:
            return httpx.Response(400, text='{"error": "response_format json_object unsupported"}')
        # Subsequent calls return Anthropic-style usage keys
        body = {
            "model": "custom-model",
            "choices": [{"finish_reason": "stop", "message": {"content": '```json\n{"ok":true}\n```'}}],
            "usage": {"input_tokens": 110, "output_tokens": 25, "cache_read_input_tokens": 40},
        }
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    try:
        prov = OpenAICompatProvider()
        # Call 1: tries json_object -> gets 400 -> caches False -> succeeds without json_object
        r1 = await prov.chat_completion(
            messages=[{"role": "user", "content": "hi"}], max_tokens=50, json_mode=True
        )
        assert r1.input_tokens == 110
        assert r1.output_tokens == 25
        assert r1.cached_input_tokens == 40
        assert r1.usage_source == "provider"
        assert len(sent_payloads) == 2

        # Call 2: immediately skips response_format (zero wasted 400 calls!)
        r2 = await prov.chat_completion(
            messages=[{"role": "user", "content": "hi2"}], max_tokens=50, json_mode=True
        )
        assert len(sent_payloads) == 3
        assert "response_format" not in sent_payloads[-1]
        assert r2.usage_source == "provider"
    finally:
        key_vault.clear_key()


@pytest.mark.asyncio
async def test_provider_missing_usage_marked_estimated(monkeypatch):
    key_vault.configure(
        base_url="https://no-usage.example.com/v1",
        model="local-llm",
        api_key="sk-test-1234567890",
    )

    async def _fake_post(self, url, **kwargs):
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
    try:
        prov = OpenAICompatProvider()
        res = await prov.chat_completion(
            messages=[{"role": "user", "content": "hello world"}], max_tokens=50
        )
        assert res.usage_source == "estimated"
        assert res.input_tokens > 0 and res.output_tokens > 0
    finally:
        key_vault.clear_key()


@pytest.mark.asyncio
async def test_adaptive_retry_for_thinking_model_length_truncation(temp_db):
    key_vault.configure(
        base_url="https://thinking.example.com/v1",
        model="thinking-model",
        api_key="sk-test-1234567890",
    )
    seen_max_tokens: list[int] = []

    class ThinkingFakeProvider:
        def reset_capabilities(self) -> None:
            pass

        async def chat_completion(self, *, max_tokens, **kwargs) -> ProviderResult:
            seen_max_tokens.append(max_tokens)
            if max_tokens < 500:
                return ProviderResult(
                    content="H",  # truncated because thinking tokens filled max_tokens
                    input_tokens=150,
                    cached_input_tokens=0,
                    output_tokens=120,
                    usage_source="provider",
                    latency_ms=300,
                    model="thinking-model",
                    provider_host="thinking.example.com",
                    finish_reason="length",
                )
            return ProviderResult(
                content='{"i":["search"],"s":{},"u":[],"n":[],"r":[],"m":null}',
                input_tokens=180,
                cached_input_tokens=0,
                output_tokens=45,
                usage_source="provider",
                latency_ms=400,
                model="thinking-model",
                provider_host="thinking.example.com",
                finish_reason="stop",
            )

    try:
        meter = TokenMeter(temp_db)
        gw = LLMGateway(database=temp_db, meter=meter, live_provider=ThinkingFakeProvider())
        res = await gw.call_json(
            agent="nlu",
            purpose="understand",
            messages=[{"role": "user", "content": "tim nha"}],
            max_tokens=180,
            task_id="T_THINK",
            max_retries=1,
            use_cache=False,
        )
        assert res["data"]["i"] == ["search"]
        assert seen_max_tokens[0] == 180
        assert seen_max_tokens[1] >= 1024  # Adaptive headroom scaled up cleanly!
        assert len(meter.list_calls(task_id="T_THINK")) == 2
    finally:
        key_vault.clear_key()
