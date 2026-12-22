"""Pinned browser address bars (F186, contract D4/D8, ADR 0052): data only.

An entry is only ever added from a read-only probe fixture (`hc-focus-probe`, batch B B1), never guessed.
A browser with no entry keeps every Return a send; Safari has none yet (not probed). A pin matches exactly:
bundle id, AX role, AX subrole (None: the probe saw none) and the field's own label as the walker emits it.
The label is an extra condition that only narrows the match, and it pins the browser UI to English. The other
fields record where the facts came from (versions, date, fixture path) and are never matched.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class OmniboxPin:
    bundle_id: str
    role: str
    subrole: str | None
    label: str
    browser_version: str
    macos_version: str
    probed: str
    fixture: str


# chrome-focus (ADR 0065): Chrome 159's address bar, read from the real walk (the fixture says how).
CHROME_159 = OmniboxPin(
    bundle_id="com.google.Chrome",
    role="AXTextField",
    subrole=None,
    label="Address and search bar",
    browser_version="159.0.8154.113",
    macos_version="27.2.1 (26B131)",
    probed="2026-12-22",
    fixture="tests/fixtures/omnibox/chrome-159.0.8154.113-macos27.2.1.json",
)

PINS: tuple[OmniboxPin, ...] = (CHROME_159,)

__all__ = ["PINS", "OmniboxPin"]
