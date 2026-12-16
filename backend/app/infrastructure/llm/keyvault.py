from __future__ import annotations

import logging
import os
import re
import threading
from typing import Literal
from urllib.parse import urlparse

from app.infrastructure.llm.presets import PRESETS_BY_ID, detect_provider_from_key

BEARER_RE = re.compile(r"(?i)(Bearer\s+)[^\s\"',;]+")
GENERIC_KEY_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,}|AQ\.[0-9A-Za-z_\-]{16,}|gsk_[A-Za-z0-9]{16,})\b"
)

CredentialSource = Literal["none", "env", "ui"]

ENV_PROVIDER_ORDER: list[tuple[str, str]] = [
    ("OPENAI_API_KEY", "openai"),
    ("GEMINI_API_KEY", "gemini"),
    ("GOOGLE_API_KEY", "gemini"),
    ("OPENROUTER_API_KEY", "openrouter"),
    ("ANTHROPIC_API_KEY", "anthropic"),
    ("DEEPSEEK_API_KEY", "deepseek"),
    ("GROQ_API_KEY", "groq"),
]


class KeyVault:
    """
    Process-RAM-only vault for judge BYOK credentials.
    Supports BOTH UI configuration and zero-friction environment-variable bootstrap
    at process startup (never persists keys to SQLite, files, logs, cookies, or responses).
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._base_url: str = ""
        self._model: str = ""
        self._secondary_model: str | None = None
        self._api_key: str | None = None
        self._allow_empty_key: bool = False
        self._source: CredentialSource = "none"

    def configure(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        secondary_model: str | None = None,
        keep_existing_key: bool = False,
        source: CredentialSource = "ui",
    ) -> None:
        with self._lock:
            cleaned_url = (base_url or "").strip().rstrip("/")
            cleaned_model = (model or "").strip()
            self._base_url = cleaned_url
            self._model = cleaned_model
            self._secondary_model = (secondary_model or "").strip() or None

            if api_key is not None and api_key.strip() != "":
                self._api_key = api_key.strip()
                self._allow_empty_key = False
                self._source = source
            elif keep_existing_key and (self._api_key or self._allow_empty_key):
                return
            else:
                host = (urlparse(cleaned_url).hostname or "").lower()
                if cleaned_url and cleaned_model and host in ("localhost", "127.0.0.1", "host.docker.internal"):
                    self._api_key = None
                    self._allow_empty_key = True
                    self._source = source
                else:
                    self._api_key = None
                    self._allow_empty_key = False
                    self._source = "none"

    def load_from_env(self, *, override_existing: bool = False) -> bool:
        """
        Bootstrap RAM-only credentials from process environment variables so judges can run:
          GEMINI_API_KEY=... docker compose up
          OPENAI_API_KEY=sk-... docker compose up
          GOFIND_LLM_API_KEY=... [GOFIND_LLM_BASE_URL=...] [GOFIND_LLM_MODEL=...] docker compose up
        Returns True if live credentials were loaded into RAM.
        """
        with self._lock:
            if not override_existing and self.is_live():
                return False

            explicit_key = (os.getenv("GOFIND_LLM_API_KEY") or "").strip()
            explicit_url = (os.getenv("GOFIND_LLM_BASE_URL") or "").strip()
            explicit_model = (os.getenv("GOFIND_LLM_MODEL") or "").strip()
            explicit_secondary = (os.getenv("GOFIND_LLM_SECONDARY_MODEL") or "").strip() or None

            # 1. Explicit GOFIND_LLM_* configuration (with automatic provider detection if URL/model omitted)
            if explicit_key or (explicit_url and explicit_model):
                detected = detect_provider_from_key(explicit_key) if explicit_key else None
                base_url = explicit_url or (detected["base_url"] if detected else "")
                model = explicit_model or (detected["default_model"] if detected else "")
                if base_url and model:
                    self.configure(
                        base_url=base_url,
                        model=model,
                        api_key=explicit_key or None,
                        secondary_model=explicit_secondary,
                        source="env",
                    )
                    return self.is_live()

            # 2. Standard provider env vars (OPENAI_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY, ...)
            for env_name, preset_id in ENV_PROVIDER_ORDER:
                val = (os.getenv(env_name) or "").strip()
                if val:
                    preset = PRESETS_BY_ID[preset_id]
                    self.configure(
                        base_url=explicit_url or preset["base_url"],
                        model=explicit_model or preset["default_model"],
                        api_key=val,
                        secondary_model=explicit_secondary,
                        source="env",
                    )
                    return self.is_live()

            return False

    def clear_key(self) -> None:
        with self._lock:
            self._api_key = None
            self._allow_empty_key = False
            self._source = "none"

    def is_live(self) -> bool:
        with self._lock:
            return bool(self._base_url and self._model and (self._api_key or self._allow_empty_key))

    def has_key(self) -> bool:
        with self._lock:
            return bool(self._api_key)

    def get_public_status(self) -> dict[str, object]:
        with self._lock:
            return {
                "base_url": self._base_url,
                "model": self._model,
                "secondary_model": self._secondary_model,
                "has_key": bool(self._api_key),
                "key_masked": "••••••••" if self._api_key else None,
                "mode": "live" if self.is_live() else "mock",
                "provider_host": self.provider_host(),
                "credential_source": self._source if self.is_live() else "none",
            }

    def get_credentials(self) -> tuple[str, str, str | None, str | None]:
        """Internal accessor used ONLY by OpenAICompatProvider."""
        with self._lock:
            return self._base_url, self._model, self._api_key, self._secondary_model

    def provider_host(self) -> str:
        with self._lock:
            if not self._base_url:
                return "mock.local"
            parsed = urlparse(self._base_url)
            return parsed.netloc or parsed.path or "custom"

    def current_secret_for_redaction(self) -> str | None:
        with self._lock:
            return self._api_key

    def __repr__(self) -> str:
        return f"<KeyVault mode={'live' if self.is_live() else 'mock'} host={self.provider_host()} src={self._source}>"


key_vault = KeyVault()


def sanitize_secret_text(text: str) -> str:
    """Scrub live API key and common key/Bearer tokens from any log or error string."""
    if not text:
        return text
    out = str(text)
    live_key = key_vault.current_secret_for_redaction()
    if live_key and len(live_key) >= 4:
        out = out.replace(live_key, "[REDACTED_KEY]")
    out = BEARER_RE.sub(r"\1[REDACTED_KEY]", out)
    out = GENERIC_KEY_RE.sub("[REDACTED_KEY]", out)
    return out


class SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = sanitize_secret_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    sanitize_secret_text(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (sanitize_secret_text(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
        return True


def install_log_redactors() -> None:
    redactor = SecretRedactingFilter()
    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "httpcore", "fastapi"):
        logger = logging.getLogger(logger_name)
        if not any(isinstance(f, SecretRedactingFilter) for f in logger.filters):
            logger.addFilter(redactor)
