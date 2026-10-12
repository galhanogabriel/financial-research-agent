"""Settings: what `reasoning_effort` is when nobody chose a value, and that a chosen value is kept.

The default is "not sent". A live comparison on gemini-3.1-flash-lite (2026-10-12,
tests/fixtures/llm/reasoning_effort_ab.json) billed 1 output token without the parameter
and 124 with `low`, so sending it must be a deliberate choice, never an inherited default.
"""

from pathlib import Path

import pytest
from dotenv import dotenv_values

from fra.config import Settings, load_settings

ENV_EXAMPLE = Path(__file__).parents[2] / ".env.example"


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Test test@example.com")
    monkeypatch.setenv("LLM_API_KEY", "not-a-real-key")
    monkeypatch.delenv("LLM_REASONING_EFFORT", raising=False)
    return monkeypatch


def test_settings_built_directly_send_no_reasoning_effort():
    settings = Settings(sec_user_agent="Test test@example.com", llm_base_url="https://llm.example.com/v1",
                        llm_model="some-model", llm_api_key="k")
    assert settings.llm_reasoning_effort is None


def test_absent_variable_means_not_sent(env):
    assert load_settings(env_file=None).llm_reasoning_effort is None


@pytest.mark.parametrize("blank", ["", "   "])
def test_empty_variable_means_not_sent(env, blank):
    env.setenv("LLM_REASONING_EFFORT", blank)
    assert load_settings(env_file=None).llm_reasoning_effort is None


@pytest.mark.parametrize("raw,expected", [("low", "low"), (" medium ", "medium"), ("none", "none")])
def test_a_value_the_user_set_is_kept(env, raw, expected):
    env.setenv("LLM_REASONING_EFFORT", raw)
    assert load_settings(env_file=None).llm_reasoning_effort == expected


def test_env_example_leaves_reasoning_effort_empty(env, tmp_path):
    """Copying .env.example must not switch the parameter on."""
    assert dotenv_values(ENV_EXAMPLE)["LLM_REASONING_EFFORT"] == ""
    copy = tmp_path / ".env"
    copy.write_text(ENV_EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
    for name in dotenv_values(ENV_EXAMPLE):          # so the copied file decides, not this machine's environment
        if name not in ("SEC_USER_AGENT", "LLM_API_KEY"):
            env.delenv(name, raising=False)
    assert load_settings(env_file=copy).llm_reasoning_effort is None
