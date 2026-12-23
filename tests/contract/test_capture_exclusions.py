"""vision-core: the client never captures (and refuses when in front) every hard-deny system app; the Swift
list
in HCCapture/DisplayCapture.swift holds every bundle of hard_deny.toml's system_security table and the self
prefix."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SWIFT = ROOT / "app/Sources/HCCapture/DisplayCapture.swift"
RULES = ROOT / "brain/hc/safety/rules/hard_deny.toml"


def test_capture_exclusions_cover_hard_deny() -> None:
    text = SWIFT.read_text(encoding="utf-8")
    listed = set(
        re.findall(r'"([A-Za-z0-9.-]+)"', text.split("public static let bundles", 1)[1].split("]", 1)[0])
    )
    rules = tomllib.loads(RULES.read_text(encoding="utf-8"))
    assert set(rules["system_security"]["bundles"]) <= listed
    assert rules["self"]["prefixes"] == ["dev.handcuffs"] and 'selfPrefix = "dev.handcuffs"' in text
    assert {"com.1password.1password", "com.bitwarden.desktop", "com.lastpass.LastPass"} <= listed
