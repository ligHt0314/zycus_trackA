"""Thin Google Gemini API wrapper (google-genai) with structured output, retry, and call cap."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_MAX_CALLS = 20
_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"


def _load_dotenv(env_path: Path = _ROOT_ENV) -> None:
    """Load simple KEY=VALUE pairs from .env without overwriting existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        if key:
            os.environ.setdefault(key, val)


def get_setting(name: str) -> str | None:
    """Read a setting from environment variables (after loading .env)."""
    _load_dotenv()
    val = os.getenv(name)
    return val.strip() if val and val.strip() else None


def _sanitize_error(message: str, secret: str) -> str:
    """Never let a secret value leak into error logs or UI messages."""
    cleaned = message.strip().replace("\n", " ")
    if secret and secret in cleaned:
        cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned[:240]


class LLMClient:
    """Minimal swappable client behind llm.py using the Google Gemini API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        max_calls: int | None = None,
        client: Any | None = None,
    ) -> None:
        _load_dotenv()
        if api_key is not None:
            resolved_key = api_key
        else:
            resolved_key = get_setting("GEMINI_API_KEY") or get_setting("GOOGLE_API_KEY") or ""
        self.api_key = resolved_key.strip()
        self.model = (model or get_setting("LLM_MODEL") or DEFAULT_MODEL).strip()
        self.max_calls = int(
            max_calls
            if max_calls is not None
            else (get_setting("MAX_LLM_CALLS_PER_SESSION") or str(DEFAULT_MAX_CALLS))
        )
        self.calls_made = 0
        self._client = client

    def availability(self) -> tuple[bool, str]:
        """Return (is_available, human_readable_reason) without exposing secrets."""
        if self._client is not None:
            return True, f"configured ({self.model})"
        missing: list[str] = []
        if not self.api_key:
            missing.append("GEMINI_API_KEY")
        if not self.model:
            missing.append("LLM_MODEL")
        if missing:
            return False, f"missing: {', '.join(missing)}"
        return True, f"configured ({self.model})"

    @property
    def available(self) -> bool:
        ok, _ = self.availability()
        return ok

    def _get_client(self) -> Any:
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def call_structured(
        self,
        *,
        system: str,
        user_content: str,
        schema_cls: type[T],
        max_tokens: int = 1024,
        timeout: float = 25.0,
    ) -> tuple[T | None, str | None]:
        """Call Gemini with Pydantic response_schema, validate output, retry once on failure."""
        ok, reason = self.availability()
        if not ok:
            return None, f"Model unavailable ({reason})."
        if self.calls_made >= self.max_calls:
            return None, f"Per-session model call cap ({self.max_calls}) reached."

        from google.genai import types

        contents = user_content
        last_error: str | None = None

        for attempt in range(2):
            if self.calls_made >= self.max_calls:
                return None, f"Per-session model call cap ({self.max_calls}) reached."
            self.calls_made += 1
            try:
                config = types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_schema=schema_cls,
                    max_output_tokens=max_tokens,
                    temperature=0.0,
                    http_options=types.HttpOptions(timeout=int(timeout * 1000)),
                )
                resp = self._get_client().models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
                text = (getattr(resp, "text", None) or "").strip()
                parsed = schema_cls.model_validate_json(text)
                return parsed, None
            except ValidationError as exc:
                last_error = f"Invalid structured output: {exc.error_count()} validation error(s)."
                if attempt == 0:
                    contents = (
                        f"{user_content}\n\n"
                        f"Your previous output failed JSON schema validation: {exc}. "
                        "Return valid JSON only matching the schema."
                    )
            except Exception as exc:  # timeout / network / API error
                detail = _sanitize_error(str(exc), self.api_key)
                last_error = f"Model call failed ({type(exc).__name__}: {detail})" if detail else f"Model call failed ({type(exc).__name__})."
                if attempt == 0:
                    continue

        return None, last_error or "Model call failed."
