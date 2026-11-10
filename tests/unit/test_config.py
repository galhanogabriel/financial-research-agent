"""Settings: what `reasoning_effort` is when nobody chose a value, and that a chosen value is kept.

The default is "not sent". A live comparison on gemini-3.1-flash-lite (2026-10-12,
tests/fixtures/llm/reasoning_effort_ab.json) billed 1 output token without the parameter
and 124 with `low`, so sending it must be a deliberate choice, never an inherited default.
"""

from pathlib import Path

import pytest
from dotenv import dotenv_values

from fra.config import Settings, load_settings
from fra.errors import ConfigError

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


# --- S2 WS3: the setup errors a new user sees ------------------------------------------

OPTIONAL = ("LLM_STRUCTURED_OUTPUT", "REPORT_LANGUAGE", "LLM_TIMEOUT_SECONDS", "MAX_COST_PER_RUN_USD")


@pytest.fixture
def clean_env(env):
    """The `env` fixture's fake values, with every optional setting at its default."""
    for name in OPTIONAL:
        env.delenv(name, raising=False)
    return env


def test_sec_user_agent_must_be_set_and_contain_an_email(clean_env):
    for value in (None, "Jane Doe"):
        if value is None:
            clean_env.delenv("SEC_USER_AGENT")
        else:
            clean_env.setenv("SEC_USER_AGENT", value)
        with pytest.raises(ConfigError, match="SEC_USER_AGENT is required, with a contact email"):
            load_settings(env_file=None)


def test_llm_api_key_is_required_only_when_the_llm_is_used(clean_env):
    clean_env.delenv("LLM_API_KEY")
    with pytest.raises(ConfigError, match="LLM_API_KEY is required"):
        load_settings(env_file=None)
    assert load_settings(env_file=None, require_llm=False).llm_api_key == ""


def test_every_invalid_choice_is_reported_in_one_error(clean_env):
    clean_env.setenv("LLM_STRUCTURED_OUTPUT", "xml")
    clean_env.setenv("REPORT_LANGUAGE", "fr")
    with pytest.raises(ConfigError) as exc:
        load_settings(env_file=None)
    message = str(exc.value)
    assert 'LLM_STRUCTURED_OUTPUT must be "json_schema" or "json_object".' in message
    assert "REPORT_LANGUAGE must be one of ('en', 'pt')." in message


def test_non_numeric_limits_are_reported(clean_env):
    clean_env.setenv("LLM_TIMEOUT_SECONDS", "two minutes")
    with pytest.raises(ConfigError, match="LLM_TIMEOUT_SECONDS and MAX_COST_PER_RUN_USD must be numbers"):
        load_settings(env_file=None)
