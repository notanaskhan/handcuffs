"""F154 item 5 (docs/sprints/F154.md § 0.3): the shared vectors (tests/golden/routing_setup/vectors.json)
that the Swift view rules also run (RuleVectorTests). An entry Swift accepts must be accepted by the brain's
own rules (`timing.check_model`, the rule for every provider the setup types a model for: the local
ones, never gemini); an entry Swift refuses must be refused by the brain unless it is marked
`swift_stricter`. URL entries with a `host` also pin the host httpx reads (the app's normalised ASCII
host, item 3)."""

import contextlib
from typing import Any

import httpx
import pytest

from hc.providers import http_common as http
from hc.telemetry.timing import check_model
from unit.setup.setup_helpers import vectors

ENTRIES = vectors()


def brain_accepts_model(value: str) -> bool:
    ok = True
    try:
        check_model(value)
    except TypeError, ValueError:
        ok = False
    return ok


def brain_accepts_url(value: str) -> bool:
    ok = False
    with contextlib.suppress(Exception):
        http.check_base_url(value)
        ok = True
    return ok


def accepts(entry: dict[str, Any]) -> bool:
    return (
        brain_accepts_model(entry["value"]) if entry["kind"] == "model" else brain_accepts_url(entry["value"])
    )


def test_the_vectors_cover_both_kinds_and_both_answers() -> None:
    kinds = {(e["kind"], e["accept"]) for e in ENTRIES}
    assert kinds == {("model", True), ("model", False), ("url", True), ("url", False)}
    assert len(ENTRIES) >= 40


@pytest.mark.parametrize("entry", ENTRIES, ids=lambda e: f"{e['kind']}:{e['value'][:40]!r}")
def test_swift_is_never_looser_than_the_brain(entry: dict[str, Any]) -> None:
    if entry["accept"]:
        assert accepts(entry)
        assert not entry["swift_stricter"]
    elif not entry["swift_stricter"]:
        assert not accepts(entry)
    else:
        assert accepts(entry)  # marked stricter: the brain really would take it


@pytest.mark.parametrize("entry", [e for e in ENTRIES if "host" in e], ids=lambda e: e["value"][:40])
def test_the_normalised_host_is_the_one_httpx_reads(entry: dict[str, Any]) -> None:
    assert httpx.URL(entry["value"]).raw_host.decode("ascii") == entry["host"]
