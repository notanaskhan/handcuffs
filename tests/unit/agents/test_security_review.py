"""F108 security review fixes: the id is secret-checked (MEDIUM), personality and notes stay out of repr,
ensure_folder maps OS errors to fixed text, combining marks and cross-field env values, tighter models."""

import os
import stat
import unicodedata
from pathlib import Path

import pytest

from hc.agents import ProfileError, ProfileStore, parse_profile
from hc.core import redact
from unit.agents.support import full, refused

PAT = "ghp_" + "Zq8vN3kLp2Xw7Rt5Ym4Hb6Jd9Fs1Gc0Ab12"


@pytest.mark.parametrize("tail", [PAT, "a1B2" * 15, "sk-ant-abc123"])
def test_id_with_a_key_shaped_tail_is_refused(tail: str) -> None:
    aid = "agt_" + tail
    data = full()
    data["id"] = aid
    refused(data, "agent profile id: looks like a secret", file_id=aid, secret=tail)


def test_id_holding_an_env_value_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    value = "envvalue_9876543"
    monkeypatch.setenv("HC_OPENAI_WORK", value)
    aid = "agt_" + value
    data = full()
    data["id"] = aid
    refused(data, "agent profile id: looks like a secret", file_id=aid, secret=value)


def test_minted_and_builtin_ids_pass() -> None:
    from hc.core.ids import AgentId

    for aid in (str(AgentId.new()), "agt_cli", "agt_ada"):
        data = full()
        data["id"] = aid
        assert parse_profile(data, file_id=aid).id == aid


def test_repr_hides_personality_and_notes() -> None:
    data = full()
    data["personality"] = "PERSONA-CANARY-31"
    data["notes"] = "NOTES-CANARY-32"
    text = repr(parse_profile(data, file_id="agt_ada"))
    assert "PERSONA-CANARY" not in text and "NOTES-CANARY" not in text
    assert "agt_ada" in text


def test_unwritable_parent_is_a_fixed_error(tmp_path: Path) -> None:
    parent = tmp_path / "locked"
    parent.mkdir()
    os.chmod(parent, 0o500)
    try:
        store = ProfileStore(parent / "handcuffs" / "agents")
        with pytest.raises(ProfileError) as info:
            store.save(parse_profile(full(), file_id="agt_ada"))
    finally:
        os.chmod(parent, stat.S_IRWXU)
    assert str(info.value) == "agent profile could not be saved"
    assert str(tmp_path) not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_fchmod_failure_is_a_fixed_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(fd: int, mode: int) -> None:
        raise OSError(1, "nope", str(tmp_path))

    monkeypatch.setattr(os, "fchmod", boom)
    with pytest.raises(ProfileError) as info:
        ProfileStore(tmp_path / "agents").save(parse_profile(full(), file_id="agt_ada"))
    assert str(info.value) == "agent profile could not be saved"
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_combining_marks_cannot_split_a_key() -> None:
    assert redact.has_secret("s\u0301k-ant-abc")
    data = full()
    data["notes"] = "use s\u0301k-ant-abcdef"
    refused(data, "agent profile notes: looks like a secret")


def test_combining_marks_do_not_change_scrub() -> None:
    assert redact.scrub("caf\u00e9 cafe\u0301") == "caf\u00e9 caf\u00e9"


NFC = unicodedata.normalize("NFC", "cl\u00e9-secr\u00e8te-9876")
NFD = unicodedata.normalize("NFD", NFC)


@pytest.mark.parametrize(("env", "text"), [(NFC, NFC), (NFC, NFD), (NFD, NFC), (NFD, NFD)])
def test_non_ascii_env_value_is_caught_in_either_form(
    monkeypatch: pytest.MonkeyPatch, env: str, text: str
) -> None:
    monkeypatch.setenv("HC_GEMINI_KEY", env)
    assert redact.has_secret(f"note {text} end")
    data = full()
    data["notes"] = f"remember {text}"
    refused(data, "agent profile notes: looks like a secret", secret=text)


def test_non_ascii_env_value_split_across_fields_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_GEMINI_KEY", NFC)
    data = full()
    data["personality"] = "x " + NFD[:6]
    data["specialty_prompt"] = NFD[6:] + " y"
    refused(data, "agent profile: looks like a secret")


def test_env_value_split_across_adjacent_fields_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    value = "splitvalue12345678"
    monkeypatch.setenv("HC_ANTHROPIC_KEY", value)
    data = full()
    data["personality"] = "end " + value[:9]
    data["specialty_prompt"] = value[9:] + " start"
    refused(data, "agent profile: looks like a secret", secret=value)


@pytest.mark.parametrize(
    "model",
    ["../etc", "a/../b", "host:8080/v1", "localhost:11434/api", "/abs", "a/", "x..y"],
)
def test_model_rule_refuses_path_and_host_shapes(model: str) -> None:
    data = full()
    data["models"]["planner"] = {"provider": "openrouter", "model": model}
    refused(data, "agent profile models.planner.model: bad format")


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("openrouter", "anthropic/claude-fast"),
        ("ollama", "qwen3:4b"),
        ("ollama", "llama3.1:8b-instruct-q4"),
        ("openai", "gpt-5.1-mini"),
        ("openrouter", "llama-3-1-instruct-turbo-preview-2025"),
        ("gemini", "gemini-2.5-flash"),
    ],
)
def test_model_rule_keeps_real_ids(provider: str, model: str) -> None:
    data = full()
    data["models"]["planner"] = {"provider": provider, "model": model}
    assert parse_profile(data, file_id="agt_ada").models.planner is not None


@pytest.mark.parametrize("model", ["models/gemini-pro", "gemini:pro"])
def test_gemini_model_is_one_path_segment(model: str) -> None:
    """Same as providers.gemini.model_ok: the model goes into the URL path."""
    data = full()
    data["models"]["planner"] = {"provider": "gemini", "model": model}
    refused(data, "agent profile models.planner.model: bad format")
