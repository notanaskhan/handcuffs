"""F154 test step 1, the refused half (docs/sprints/F154.md § 0.2, § 0.3): for each choice the app's view
refuses, the would-be file (built by raw insertion, no escaping, with `allow_custom_host = true` so only the
property under test can fail) is refused by the brain too, or `tomllib` reads a different planner than the
user meant (an injection). Entries marked `swift_stricter` are refused by the app on purpose although the
brain would accept them; they never need the brain to agree. So the view is never looser than the brain."""

import contextlib
import tomllib
from pathlib import Path
from typing import Any

import pytest

from hc.providers.routing import RoutingError
from unit.setup.setup_helpers import HEADER, load, refused

ENTRIES = refused()


def would_be(entry: dict[str, Any]) -> bytes:
    lines = [
        HEADER.rstrip("\n"),
        "[planner]",
        f'provider = "{entry["provider"]}"',
        f'model = "{entry["model"]}"',
    ]
    if entry["entered"]:
        lines += [f'base_url = "{entry["entered"]}"', "allow_custom_host = true"]
    return ("\n".join(lines) + "\n").encode("utf-8")


def test_every_reason_is_one_the_app_knows() -> None:
    known = {"unknownProvider", "modelNotOffered", "modelInvalid", "httpRemote", "credentials",
             "queryOrFragment", "trailingDot", "percent", "scheme", "ipv6", "badCharacter",
             "tooLong"}  # fmt: skip
    assert {e["reason"] for e in ENTRIES} <= known


@pytest.mark.parametrize("entry", [e for e in ENTRIES if not e["swift_stricter"]], ids=lambda e: e["reason"])
def test_the_brain_refuses_it_too_or_reads_another_planner(tmp_path: Path, entry: dict[str, Any]) -> None:
    raw = would_be(entry)
    accepted = None
    with contextlib.suppress(RoutingError):
        accepted = load(tmp_path, raw)
    if accepted is None:
        return
    planner = tomllib.loads(raw.decode("utf-8"))["planner"]  # an injection that still parses
    assert (planner.get("provider"), planner.get("model")) != (entry["provider"], entry["model"])


@pytest.mark.parametrize("entry", [e for e in ENTRIES if e["swift_stricter"]], ids=lambda e: e["reason"])
def test_a_stricter_refusal_really_is_stricter(tmp_path: Path, entry: dict[str, Any]) -> None:
    """Marked stricter: the brain would accept the would-be file (so the mark is never a hiding place)."""
    load(tmp_path, would_be(entry))
