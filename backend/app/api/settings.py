from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from app.llm.gateway import llm_gateway
from app.llm.keyvault import key_vault

router = APIRouter(prefix="/api/settings", tags=["settings"])

PROVIDER_PRESETS = [
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "key_prefix_hint": "sk-",
        "note": "Hỗ trợ gpt-4o-mini, gpt-4.1-mini, gpt-4o...",
    },
    {
        "id": "gemini",
        "label": "Google Gemini (OpenAI-compat)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-3.5-flash-lite",
        "key_prefix_hint": "AIza / AQ.",
        "note": "Endpoint tương thích OpenAI chính thức của Google AI Studio",
    },
    {
        "id": "openrouter",
        "label": "OpenRouter (Mọi Agent)",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openai/gpt-4o-mini",
        "key_prefix_hint": "sk-or-",
        "note": "Chạy OpenAI, Claude, Gemini, DeepSeek, Qwen qua 1 key",
    },
    {
        "id": "anthropic",
        "label": "Anthropic Claude (OpenAI-compat)",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-3-5-haiku-latest",
        "key_prefix_hint": "sk-ant-",
        "note": "Endpoint tương thích OpenAI của Anthropic",
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "key_prefix_hint": "",
        "note": "Tương thích OpenAI Chat Completions",
    },
    {
        "id": "groq",
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "key_prefix_hint": "gsk_",
        "note": "Tốc độ cao, tương thích OpenAI",
    },
    {
        "id": "ollama",
        "label": "Ollama (Local / Miễn phí)",
        "base_url": "http://host.docker.internal:11434/v1",
        "default_model": "qwen2.5:7b",
        "key_prefix_hint": "",
        "note": "Chạy cục bộ không cần API Key (hoặc nhập 'ollama')",
    },
    {
        "id": "custom",
        "label": "Custom OpenAI-Compatible",
        "base_url": "",
        "default_model": "",
        "key_prefix_hint": "",
        "note": "LiteLLM, vLLM, Azure OpenAI proxy, bất kỳ endpoint tương thích nào",
    },
]


class LLMSettingsRequest(BaseModel):
    base_url: str
    model: str
    api_key: str | None = None
    secondary_model: str | None = None
    keep_existing_key: bool = False


@router.get("/llm")
def get_llm_settings() -> dict[str, Any]:
    return {
        **key_vault.get_public_status(),
        "presets": PROVIDER_PRESETS,
    }


@router.put("/llm")
def put_llm_settings(body: LLMSettingsRequest) -> dict[str, Any]:
    key_vault.configure(
        base_url=body.base_url,
        model=body.model,
        api_key=body.api_key,
        secondary_model=body.secondary_model,
        keep_existing_key=body.keep_existing_key,
    )
    llm_gateway.clear_cache()
    return {
        **key_vault.get_public_status(),
        "presets": PROVIDER_PRESETS,
    }


@router.delete("/llm/key")
def delete_llm_key() -> dict[str, Any]:
    key_vault.clear_key()
    llm_gateway.clear_cache()
    return {
        **key_vault.get_public_status(),
        "presets": PROVIDER_PRESETS,
    }


@router.post("/llm/test")
async def test_llm_connection() -> dict[str, Any]:
    return await llm_gateway.test_connection()
