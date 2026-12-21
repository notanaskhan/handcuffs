"""Shared helpers for the F154 setup tests: the golden folders and a private (0700 / 0600) routing file."""

import json
import os
from pathlib import Path
from typing import Any

from hc.providers.routing import RoutingConfig, load_routing

REPO = Path(__file__).resolve().parents[3]
SETUP = REPO / "tests/golden/routing_setup"
SCAN = REPO / "tests/golden/routing_scan"
HEADER = "# Written by handcuffs model setup. Edits here are replaced the next time you save in the app.\n"


def manifest() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = json.loads((SETUP / "manifest.json").read_text(encoding="utf-8"))
    return entries


def refused() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = json.loads((SETUP / "refused.json").read_text(encoding="utf-8"))
    return entries


def vectors() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = json.loads((SETUP / "vectors.json").read_text(encoding="utf-8"))
    return entries


def private_file(tmp: Path, raw: bytes) -> Path:
    """`raw` as routing.toml (0600) in a fresh 0700 folder, the layout the app writes."""
    folder = tmp / "handcuffs"
    folder.mkdir(mode=0o700)
    os.chmod(folder, 0o700)
    path = folder / "routing.toml"
    path.write_bytes(raw)
    os.chmod(path, 0o600)
    return path


def load(tmp: Path, raw: bytes) -> RoutingConfig:
    return load_routing(private_file(tmp, raw))
