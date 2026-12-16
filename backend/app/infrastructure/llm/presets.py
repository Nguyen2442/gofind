from __future__ import annotations

from typing import Any

PROVIDER_PRESETS: list[dict[str, Any]] = [
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "key_prefix_hint": "sk-",
        "env_var": "OPENAI_API_KEY",
        "note": "Hỗ trợ gpt-4o-mini, gpt-4.1-mini, gpt-4o...",
    },
    {
        "id": "gemini",
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-3.5-flash-lite",
        "key_prefix_hint": "AIza / AQ.",
        "env_var": "GEMINI_API_KEY",
        "note": "Endpoint tương thích OpenAI chính thức của Google AI Studio",
    },
    {
        "id": "openrouter",
        "label": "OpenRouter (Mọi Agent)",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openai/gpt-4o-mini",
        "key_prefix_hint": "sk-or-",
        "env_var": "OPENROUTER_API_KEY",
        "note": "Chạy OpenAI, Claude, Gemini, DeepSeek, Qwen qua 1 key",
    },
    {
        "id": "anthropic",
        "label": "Anthropic Claude",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-3-5-haiku-latest",
        "key_prefix_hint": "sk-ant-",
        "env_var": "ANTHROPIC_API_KEY",
        "note": "Endpoint tương thích OpenAI của Anthropic",
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "key_prefix_hint": "",
        "env_var": "DEEPSEEK_API_KEY",
        "note": "Tương thích OpenAI Chat Completions",
    },
    {
        "id": "groq",
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "key_prefix_hint": "gsk_",
        "env_var": "GROQ_API_KEY",
        "note": "Tốc độ cao, tương thích OpenAI",
    },
    {
        "id": "ollama",
        "label": "Ollama (Local)",
        "base_url": "http://host.docker.internal:11434/v1",
        "default_model": "qwen2.5:7b",
        "key_prefix_hint": "",
        "env_var": "OLLAMA_HOST",
        "note": "Chạy cục bộ không cần API Key",
    },
    {
        "id": "custom",
        "label": "Custom OpenAI-Compat",
        "base_url": "",
        "default_model": "",
        "key_prefix_hint": "",
        "env_var": "GOFIND_LLM_API_KEY",
        "note": "LiteLLM, vLLM, Azure OpenAI proxy, bất kỳ endpoint tương thích nào",
    },
]

PRESETS_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in PROVIDER_PRESETS}


def detect_provider_from_key(api_key: str) -> dict[str, Any] | None:
    """
    Heuristic provider detection from standard API key prefixes so judges can paste
    any key (via env or UI) and get the exact base_url & default model pre-filled.
    """
    k = (api_key or "").strip()
    if len(k) < 6:
        return None
    if k.startswith(("AIza", "AQ.")):
        return PRESETS_BY_ID["gemini"]
    if k.startswith("sk-or-"):
        return PRESETS_BY_ID["openrouter"]
    if k.startswith("sk-ant-"):
        return PRESETS_BY_ID["anthropic"]
    if k.startswith("gsk_"):
        return PRESETS_BY_ID["groq"]
    if k.startswith("sk-"):
        return PRESETS_BY_ID["openai"]
    return None
