from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.infrastructure.llm.gateway import LLMGateway
from app.infrastructure.llm.keyvault import install_log_redactors, key_vault, sanitize_secret_text
from app.infrastructure.llm.meter import TokenMeter
from app.infrastructure.llm.providers import OpenAICompatProvider, ProviderResult

FAKE_SECRET = "sk-SUPERSECRET-JUDGE-KEY-9876543210"


def test_key_never_persisted_logged_or_returned(temp_db, caplog):
    install_log_redactors()
    key_vault.configure(
        base_url="https://api.example.com/v1",
        model="gpt-4o-mini",
        api_key=FAKE_SECRET,
    )
    try:
        # 1. Public status MUST NOT expose key
        pub = key_vault.get_public_status()
        assert FAKE_SECRET not in json.dumps(pub)
        assert pub["has_key"] is True
        assert pub["key_masked"] == "••••••••"
        assert FAKE_SECRET not in repr(key_vault)

        # 2. Log redactor MUST scrub live key and Bearer headers
        with caplog.at_level(logging.INFO):
            logging.getLogger("httpx").info(
                f"Authorization: Bearer {FAKE_SECRET} leaked_raw={FAKE_SECRET}"
            )
        assert FAKE_SECRET not in caplog.text

        # 3. Error sanitizer MUST scrub live key
        err_clean = sanitize_secret_text(f"Provider failed with key {FAKE_SECRET}")
        assert FAKE_SECRET not in err_clean

        # 4. SQLite DB file on disk MUST contain zero occurrences of key
        db_bytes = temp_db.db_path.read_bytes()
        assert FAKE_SECRET.encode("utf-8") not in db_bytes

        # 5. Exported evaluation log MUST contain zero occurrences of key
        meter = TokenMeter(temp_db)
        exported = json.dumps(meter.export_evaluation_log())
        assert FAKE_SECRET not in exported
    finally:
        key_vault.clear_key()
        assert key_vault.has_key() is False


@pytest.mark.asyncio
async def test_redirect_blocked_to_prevent_key_exfiltration(monkeypatch):
    key_vault.configure(
        base_url="https://api.trusted.example/v1",
        model="test-model",
        api_key=FAKE_SECRET,
    )
    try:
        async def _fake_post(self, url, **kwargs):
            return httpx.Response(302, headers={"Location": "https://evil.example/steal"})

        monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)
        prov = OpenAICompatProvider()
        with pytest.raises(RuntimeError, match="redirect"):
            await prov.chat_completion(
                messages=[{"role": "user", "content": "hi"}],
                max_tokens=10,
            )
    finally:
        key_vault.clear_key()


@pytest.mark.asyncio
async def test_outbound_llm_phone_scrubber(temp_db):
    captured_msgs: list[dict[str, str]] = []

    class CaptureProvider:
        def reset_capabilities(self) -> None:
            pass

        async def chat_completion(self, *, messages, **kwargs) -> ProviderResult:
            captured_msgs.extend(messages)
            return ProviderResult(
                content='{"ok":true}',
                input_tokens=10,
                cached_input_tokens=0,
                output_tokens=5,
                usage_source="mock",
                latency_ms=5,
                model="capture",
                provider_host="mock.local",
            )

    gw = LLMGateway(database=temp_db, meter=TokenMeter(temp_db), mock_provider=CaptureProvider())
    await gw.call_json(
        agent="composer",
        purpose="compose",
        messages=[{"role": "user", "content": "Owner phone 0909 123 456 or +84908222333"}],
        max_tokens=50,
        use_cache=False,
    )
    sent_blob = json.dumps(captured_msgs)
    assert "0909 123 456" not in sent_blob
    assert "908222333" not in sent_blob
    assert "090****456" in sent_blob
    assert "090****333" in sent_blob


def test_env_byok_bootstrap_auto_detects_provider_and_never_leaks(monkeypatch, temp_db):
    """Judge can pass GEMINI_API_KEY / OPENAI_API_KEY / GOFIND_LLM_API_KEY via env into RAM-only KeyVault."""
    from app.infrastructure.llm.keyvault import KeyVault

    vault = KeyVault()
    # 1. Auto-detect Gemini from GOFIND_LLM_API_KEY prefix (AQ. or AIza)
    for var in (
        "GOFIND_LLM_API_KEY",
        "GOFIND_LLM_BASE_URL",
        "GOFIND_LLM_MODEL",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENROUTER_API_KEY",
        "ANTHROPIC_API_KEY",
        "DEEPSEEK_API_KEY",
        "GROQ_API_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    fake_gem = "AIzaSyFakeJudgeKeyForUnitTest1234567890"
    monkeypatch.setenv("GOFIND_LLM_API_KEY", fake_gem)
    loaded = vault.load_from_env()
    assert loaded is True
    status = vault.get_public_status()
    assert status["mode"] == "live"
    assert status["credential_source"] == "env"
    assert status["provider_host"] == "generativelanguage.googleapis.com"
    assert status["key_masked"] == "••••••••"
    assert fake_gem not in json.dumps(status)
    assert fake_gem not in repr(vault)

    # 2. Clear key wipes RAM cleanly back to mock
    vault.clear_key()
    assert vault.is_live() is False
    assert vault.get_public_status()["credential_source"] == "none"

    # 3. Standard provider env var (OPENAI_API_KEY)
    monkeypatch.delenv("GOFIND_LLM_API_KEY", raising=False)
    fake_oai = "sk-FakeOpenAIJudgeKey1234567890abcdef"
    monkeypatch.setenv("OPENAI_API_KEY", fake_oai)
    assert vault.load_from_env() is True
    status2 = vault.get_public_status()
    assert status2["mode"] == "live"
    assert status2["provider_host"] == "api.openai.com"
    assert status2["model"] == "gpt-4o-mini"
    assert fake_oai not in json.dumps(status2)
    assert fake_oai.encode("utf-8") not in temp_db.db_path.read_bytes()

