"""Settings loaded from environment variables (and a local .env file).

All configuration lives here so that switching provider, model or limits never
requires a code change (ADR-0001). Secrets are only ever read from the environment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

from fra.errors import ConfigError

SUPPORTED_LANGUAGES = ("en", "pt")


@dataclass(frozen=True)
class Settings:
    sec_user_agent: str
    llm_base_url: str
    llm_model: str
    llm_api_key: str = field(repr=False)  # repr=False keeps the key out of logs and tracebacks
    llm_structured_output: str = "json_schema"
    llm_reasoning_effort: str | None = None   # not sent unless LLM_REASONING_EFFORT is set
    llm_timeout_seconds: float = 120.0
    max_cost_per_run_usd: float = 0.10
    report_language: str = "en"
    cache_path: Path = Path(".cache/http_cache.sqlite3")
    runs_dir: Path = Path("runs")

    @property
    def llm_host(self) -> str:
        return urlparse(self.llm_base_url).hostname or ""


def _get(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def load_settings(*, env_file: str | Path | None = ".env", require_llm: bool = True) -> Settings:
    """Read settings from the environment, after loading `.env` if it exists.

    Values already set in the real environment take precedence over `.env`.
    """
    if env_file is not None and Path(env_file).exists():
        load_dotenv(env_file, override=False)

    problems: list[str] = []

    user_agent = _get("SEC_USER_AGENT")
    if not user_agent or "@" not in user_agent:
        problems.append(
            'SEC_USER_AGENT is required, with a contact email, e.g. "Jane Doe jane@example.com" '
            "(the SEC blocks automated requests that don't identify themselves)."
        )

    api_key = _get("LLM_API_KEY", "")
    if require_llm and not api_key:
        problems.append("LLM_API_KEY is required (for Gemini, create one in Google AI Studio).")

    structured = _get("LLM_STRUCTURED_OUTPUT", "json_schema")
    if structured not in ("json_schema", "json_object"):
        problems.append('LLM_STRUCTURED_OUTPUT must be "json_schema" or "json_object".')

    language = _get("REPORT_LANGUAGE", "en")
    if language not in SUPPORTED_LANGUAGES:
        problems.append(f"REPORT_LANGUAGE must be one of {SUPPORTED_LANGUAGES}.")

    try:
        timeout = float(_get("LLM_TIMEOUT_SECONDS", "120"))
        max_cost = float(_get("MAX_COST_PER_RUN_USD", "0.10"))
    except ValueError:
        problems.append("LLM_TIMEOUT_SECONDS and MAX_COST_PER_RUN_USD must be numbers.")
        timeout, max_cost = 120.0, 0.10

    if problems:
        raise ConfigError("Configuration problems:\n- " + "\n- ".join(problems))

    return Settings(
        sec_user_agent=user_agent,
        llm_base_url=_get("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/"),
        llm_model=_get("LLM_MODEL", "gemini-3.1-flash-lite"),
        llm_api_key=api_key or "",
        llm_structured_output=structured,
        llm_reasoning_effort=_get("LLM_REASONING_EFFORT"),
        llm_timeout_seconds=timeout,
        max_cost_per_run_usd=max_cost,
        report_language=language,
    )
