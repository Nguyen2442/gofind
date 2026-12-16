from __future__ import annotations

import logging
import re
import threading
from urllib.parse import urlparse

BEARER_RE = re.compile(r"(?i)(Bearer\s+)[^\s\"',;]+")
GENERIC_KEY_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_\-]{12,}|AIza[0-9A-Za-z_\-]{20,}|AQ\.[0-9A-Za-z_\-]{16,}|gsk_[A-Za-z0-9]{16,})\b"
)


class KeyVault:
    """
    Process-RAM-only vault for judge BYOK credentials.
    NEVER persists to disk, SQLite, environment, logs, cookies, or API responses.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._base_url: str = ""
        self._model: str = ""
        self._secondary_model: str | None = None
        self._api_key: str | None = None
        self._allow_empty_key: bool = False  # True for local Ollama-like endpoints when user sets URL+model

    def configure(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None = None,
        secondary_model: str | None = None,
        keep_existing_key: bool = False,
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
            elif not keep_existing_key:
                # Local endpoints (e.g. Ollama) can work without an API key
                host = (urlparse(cleaned_url).hostname or "").lower()
                if cleaned_url and cleaned_model and host in ("localhost", "127.0.0.1", "host.docker.internal"):
                    self._api_key = None
                    self._allow_empty_key = True
                else:
                    self._api_key = None
                    self._allow_empty_key = False

    def clear_key(self) -> None:
        with self._lock:
            self._api_key = None
            self._allow_empty_key = False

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
        return f"<KeyVault mode={'live' if self.is_live() else 'mock'} host={self.provider_host()}>"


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
