"""Pinned browser address bars (F186, contract D4/D8, ADR 0052): data only.

An entry is only ever added from a read-only probe fixture (`hc-focus-probe`, batch B B1), never guessed.
Until then the table is empty and every browser's Return stays a send. A pin matches exactly: bundle id, AX
role, AX subrole (None: the probe saw none) and the field's own label as the walker emits it. The label is an
extra condition that only narrows the match, and it pins the browser UI to English. The other fields record
where the facts came from (versions, date, fixture path) and are never matched.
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


PINS: tuple[OmniboxPin, ...] = ()

__all__ = ["PINS", "OmniboxPin"]
