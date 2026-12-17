"""F107 G-K4 (docs/sprints/F107.md § 5.3): the app's Keychain providers are exactly the brain's key
providers, and the env name the app injects for each is the routing default the brain reads and the name
its redactor masks."""

import re
from pathlib import Path

from hc.core import redact
from hc.providers import routing_config

SWIFT = Path(__file__).parents[2] / "app/Sources/HCAppCore/ProviderKeys.swift"


def swift_providers() -> list[str]:
    text = SWIFT.read_text()
    body = text[text.index("public enum KeyProvider") :]
    body = body[: body.index("\n}\n")]
    return re.findall(r'^\s*case \w+ = "([a-z_]+)"$', body, re.MULTILINE)


def test_the_app_and_brain_name_the_same_providers_in_order() -> None:
    assert swift_providers() == list(redact.KEY_PROVIDERS + redact.STT_KEY_PROVIDERS)


def test_env_and_service_names_follow_the_one_formula() -> None:
    text = SWIFT.read_text()
    assert 'public var envName: String { "HC_" + rawValue.uppercased() + "_KEY" }' in text
    assert 'public var service: String { "handcuffs-" + rawValue }' in text


def test_each_env_name_is_the_routing_default_and_masked() -> None:
    for provider in swift_providers():
        name = f"HC_{provider.upper()}_KEY"
        assert routing_config._key_env("planner", provider, None) == name
        assert redact._KEY_ENV_NAME.fullmatch(name)
