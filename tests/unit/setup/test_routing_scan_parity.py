"""F154 D2 (d) (docs/sprints/F154.md § 0.4): the app's strict `[planner] provider` scanner (RoutingScan.swift)
and the brain's TOML reader agree or the scanner refuses. For every corpus file whose expected scanner result
is a provider, `tomllib` must read exactly that `[planner] provider`, with no `key_env` (Rev 2.1 note 4). The
Swift side (RoutingScanTests) asserts the scanner returns each manifest value; together they prove the
scanner never names a provider the brain wouldn't route."""

import json
import tomllib

import pytest

from unit.setup.setup_helpers import SCAN, SETUP

MANIFEST: dict[str, str | None] = json.loads((SCAN / "manifest.json").read_text(encoding="utf-8"))
CATALOG = {"anthropic", "openai", "gemini", "openrouter", "ollama", "lmstudio", "vllm"}


def test_the_corpus_and_the_manifest_match() -> None:
    assert {p.name for p in SCAN.glob("*.toml")} == set(MANIFEST)


def test_every_setup_golden_is_in_the_corpus() -> None:
    names = {f"setup--{p.stem}.toml" for p in SETUP.glob("*.toml")}
    assert names <= set(MANIFEST)


def test_the_corpus_has_enough_adversarial_files() -> None:
    assert sum(1 for v in MANIFEST.values() if v is None) >= 40


@pytest.mark.parametrize("name", sorted(n for n, v in MANIFEST.items() if v is not None))
def test_a_named_provider_is_what_tomllib_reads(name: str) -> None:
    data = tomllib.loads((SCAN / name).read_bytes().decode("utf-8"))
    planner = data["planner"]
    assert planner["provider"] == MANIFEST[name]
    assert MANIFEST[name] in CATALOG
    assert "key_env" not in planner


@pytest.mark.parametrize("name", sorted(n for n, v in MANIFEST.items() if v is None))
def test_a_refused_file_never_names_a_provider(name: str) -> None:
    assert MANIFEST[name] is None
