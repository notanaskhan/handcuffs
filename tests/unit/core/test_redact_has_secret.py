"""F108 Rev 2 item 2: `has_secret` answers with redact's pattern set but compares only key-shaped
`HC_<PROVIDER>_*` env values; `scrub` keeps masking every HC_* value."""

import pytest

from hc.core import redact


def test_patterns_and_long_runs() -> None:
    assert redact.has_secret("token: abcdef")
    assert redact.has_secret("x" * 32)
    assert not redact.has_secret("x" * 32, long_runs=False)
    assert redact.has_secret("y" * 32 + " sk-ant-abc", long_runs=False)  # other shapes still apply
    assert not redact.has_secret("plain words, nothing here")


def test_only_key_shaped_env_names_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_PRIVATE_APP", "com.apple.TextEdit")
    monkeypatch.setenv("HC_GEMINI_WORK", "gemini-value-1234")
    assert "gemini-value-1234" in redact.key_env_values()
    assert "com.apple.TextEdit" not in redact.key_env_values()
    assert not redact.has_secret("com.apple.TextEdit")
    assert redact.has_secret("use gemini-value-1234 here")
    assert redact.scrub("com.apple.TextEdit") == redact.MASK


def test_short_env_values_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_OPENAI_KEY", "short")
    assert "short" not in redact.key_env_values()


def test_explicit_keys_replace_the_env_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_ANTHROPIC_KEY", "from-env-12345678")
    assert not redact.has_secret("from-env-12345678", keys=())
    assert redact.has_secret("given-value-xyz", keys=("given-value-xyz",))


def test_folding_is_applied() -> None:
    assert redact.has_secret("\uff53\uff4b-ant-abc")
    assert redact.has_secret("s\u200bk-ant-abc")
