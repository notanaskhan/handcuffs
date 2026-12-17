"""F108: the `models` refs and the strict JSON reader (duplicate keys, NaN, non-UTF-8, nesting)."""

import pytest

from hc.agents import ProfileError, loads, parse_profile
from hc.core import redact
from hc.providers.routing_config import CONFIG_CLASSES
from unit.agents.support import AID, full, refused

LONG_MODEL = "llama-3-1-instruct-turbo-preview-2025"  # 37 characters, no dot (F108 Rev 2 optional item)


def test_provider_list_matches_routing() -> None:
    assert set(redact.KEY_PROVIDERS) == set(CONFIG_CLASSES)


@pytest.mark.parametrize("provider", sorted(CONFIG_CLASSES))
def test_every_routing_provider_is_accepted(provider: str) -> None:
    data = full()
    data["models"]["planner"] = {
        "provider": provider,
        "model": "m-1",
        "key_env": f"HC_{provider.upper()}_KEY",
    }
    assert parse_profile(data, file_id=AID).models.planner is not None


@pytest.mark.parametrize("provider", ["on_device", "azure", "Anthropic", ""])
def test_unknown_or_stt_only_provider_refused_for_planner(provider: str) -> None:
    data = full()
    data["models"]["planner"] = {"provider": provider, "model": "m"}
    refused(data, "agent profile models.planner.provider: bad format")


@pytest.mark.parametrize(
    "stt",
    [
        {"provider": "anthropic"},
        {"provider": "on_device", "model": "x"},
        {"provider": "on_device", "key_env": "HC_X"},
    ],
)
def test_stt_is_only_on_device(stt: dict[str, str]) -> None:
    data = full()
    data["models"]["stt"] = stt
    with pytest.raises(ProfileError, match=r"^agent profile models\.stt"):
        parse_profile(data, file_id=AID)


def test_model_required_and_provider_required() -> None:
    data = full()
    data["models"]["planner"] = {"provider": "anthropic"}
    refused(data, "agent profile models.planner.model: missing")
    data["models"]["planner"] = {"model": "x"}
    refused(data, "agent profile models.planner.provider: missing")


@pytest.mark.parametrize("model", ["a" * 101, "a b", "https://host/model", "a//b", "sk-abc", "", "AIzaXYZ"])
def test_model_name_rule(model: str) -> None:
    data = full()
    data["models"]["decisions"] = {"provider": "openrouter", "model": model}
    with pytest.raises(ProfileError, match=r"^agent profile models\.decisions\.model: "):
        parse_profile(data, file_id=AID)


def test_long_model_id_without_dot_is_accepted() -> None:
    """The generic 32+ run rule would refuse it (ADR 0012); model ids are exempt from that one rule only."""
    assert redact.has_secret(LONG_MODEL)
    data = full()
    data["models"]["planner"] = {"provider": "openrouter", "model": LONG_MODEL}
    planner = parse_profile(data, file_id=AID).models.planner
    assert planner is not None and planner.model == LONG_MODEL


def test_long_alnum_run_in_a_model_is_still_refused() -> None:
    data = full()
    data["models"]["planner"] = {"provider": "openrouter", "model": "A1b2C3d4" * 5}
    refused(data, "agent profile models.planner.model: bad format")


@pytest.mark.parametrize(
    ("provider", "name", "ok"),
    [
        ("anthropic", "HC_ANTHROPIC_KEY", True),
        ("anthropic", "HC_ANTHROPIC_WORK_2", True),
        ("anthropic", "HC_OPENAI_KEY", False),
        ("anthropic", "HC_ANTHROPIC_", False),
        ("anthropic", "hc_anthropic_key", False),
        ("anthropic", "HC_ANTHROPIC_" + "K" * 33, False),
        ("openai", "OPENAI_API_KEY", False),
    ],
)
def test_key_env_names_follow_the_routing_prefix_rule(provider: str, name: str, ok: bool) -> None:
    data = full()
    data["models"]["planner"] = {"provider": provider, "model": "m", "key_env": name}
    if ok:
        planner = parse_profile(data, file_id=AID).models.planner
        assert planner is not None and planner.key_env == name
    else:
        refused(data, "agent profile models.planner.key_env: bad format")


@pytest.mark.parametrize(("name", "ok"), [("anthropic.main", True), ("a", True), ("A.main", False),
                                          (".x", False), ("x" * 65, False), ("a b", False)])  # fmt: skip
def test_key_keychain_names(name: str, ok: bool) -> None:
    data = full()
    data["models"]["planner"] = {"provider": "anthropic", "model": "m", "key_keychain": name}
    if ok:
        planner = parse_profile(data, file_id=AID).models.planner
        assert planner is not None and planner.key_keychain == name
    else:
        refused(data, "agent profile models.planner.key_keychain: bad format")


def test_only_one_key_reference() -> None:
    data = full()
    data["models"]["planner"] = {"provider": "anthropic", "model": "m", "key_env": "HC_ANTHROPIC_KEY",
                                 "key_keychain": "anthropic.main"}  # fmt: skip
    refused(data, "agent profile models.planner: set only one of key_env and key_keychain")


def test_models_jobs_may_be_null_or_absent() -> None:
    data = full()
    data["models"] = {"planner": None}
    models = parse_profile(data, file_id=AID).models
    assert models.planner is None and models.decisions is None and models.stt is None


# --- strict JSON -----------------------------------------------------------------------------------------


def _loads_refused(raw: bytes, message: str) -> None:
    with pytest.raises(ProfileError) as info:
        loads(raw)
    assert str(info.value) == message
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_duplicate_key_refused() -> None:
    _loads_refused(b'{"name": "a", "name": "b"}', "agent profile: duplicate key")


@pytest.mark.parametrize("raw", [b'{"x": NaN}', b'{"x": Infinity}', b'{"x": -Infinity}'])
def test_nan_and_infinity_refused(raw: bytes) -> None:
    _loads_refused(raw, "agent profile: not valid JSON")


@pytest.mark.parametrize("raw", [b"", b"{", b"[1,]", b"{'a': 1}", b'{"n": ' + b"9" * 5000 + b"}"])
def test_not_json(raw: bytes) -> None:
    _loads_refused(raw, "agent profile: not valid JSON")


def test_deep_nesting_is_refused_either_way() -> None:
    """Python 3.14's json may parse deep nesting; the schema then refuses it (64 KiB cap bounds the cost)."""
    deep = b'{"schema": 2, "id": "agt_ada", "name": "Ada", "labels": ' + b"[" * 30_000 + b"]" * 30_000 + b"}"
    with pytest.raises(ProfileError) as info:
        parse_profile(loads(deep), file_id=AID)
    assert str(info.value) in ("agent profile: not valid JSON", "agent profile labels: wrong type")


def test_not_utf8() -> None:
    _loads_refused(b'{"name": "\xff"}', "agent profile: not UTF-8")


def test_float_field_is_a_type_error() -> None:
    data = loads(b'{"schema": 2.5, "id": "agt_ada", "name": "Ada"}')
    refused(data, "agent profile schema: wrong type")
