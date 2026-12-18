"""F154 test step 1 and 3 (docs/sprints/F154.md § 0.2, § 0.5, § 6.1): every file the app's model setup can
write (the goldens, which the Swift renderer must reproduce byte for byte) is accepted by the brain's strict
loader, routes exactly what the manifest says, labels custom hosts as the brain does, and holds no key, key
env name, decisions route or mode."""

import tomllib
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.core.clock import FakeClock
from hc.providers.routing import Router
from unit.setup.setup_helpers import SETUP, load, manifest

ENTRIES = manifest()
IDS = [e["name"] for e in ENTRIES]
DEFAULT_HOSTS = {
    "anthropic": "api.anthropic.com", "openai": "api.openai.com",
    "gemini": "generativelanguage.googleapis.com", "openrouter": "openrouter.ai",
    "ollama": "localhost", "lmstudio": "localhost", "vllm": "localhost",
}  # fmt: skip


def test_the_golden_folder_and_the_manifest_match() -> None:
    files = {p.stem for p in SETUP.glob("*.toml")}
    assert files == set(IDS)
    assert len(IDS) == len(set(IDS))


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_each_golden_is_accepted_and_routes_what_the_manifest_says(
    tmp_path: Path, entry: dict[str, Any]
) -> None:
    raw = (SETUP / f"{entry['name']}.toml").read_bytes()
    config = load(tmp_path, raw)
    planner = config.route("planner")
    assert planner is not None
    assert planner.provider_name == entry["provider"]
    assert planner.model == entry["model"]
    assert planner.custom_host is entry["custom_host"]
    assert planner.host == entry["host"]
    assert config.route("decisions") is None
    stt = config.route("stt")
    assert stt is not None and stt.provider_name == "on_device"
    assert Router(config, clock=FakeClock()).labels() == entry["brain_label"]
    table = tomllib.loads(raw.decode("utf-8"))["planner"]
    assert table.get("base_url") == entry["normalised"]
    assert ("allow_custom_host" in table) is entry["custom_host"]


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_httpx_reads_the_entered_address_as_the_manifest_host(entry: dict[str, Any]) -> None:
    """Item 3: the app's normalisation (lowercase, default port dropped, punycode) matches httpx."""
    entered = entry["entered"].strip(" \t")
    if not entered:
        assert entry["host"] == DEFAULT_HOSTS[entry["provider"]]
        return
    url = httpx.URL(entered)
    assert url.raw_host.decode("ascii") == entry["host"]
    if entry["normalised"] is not None:
        assert httpx.URL(entry["normalised"]).raw_host == url.raw_host
        assert httpx.URL(entry["normalised"]).port == url.port


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_no_golden_holds_a_key_a_key_env_a_decisions_route_or_a_mode(entry: dict[str, Any]) -> None:
    text = (SETUP / f"{entry['name']}.toml").read_text(encoding="utf-8")
    for banned in ("HC_", "sk-", "key_env", "send_key_locally", "[decisions]", "live", "rehearsal", "mode"):
        assert banned not in text.lower().replace("model", ""), banned
    data = tomllib.loads(text)
    assert set(data) == {"planner", "stt"}
    assert data["stt"] == {"provider": "on_device"}
    assert set(data["planner"]) <= {"provider", "model", "base_url", "allow_custom_host"}
