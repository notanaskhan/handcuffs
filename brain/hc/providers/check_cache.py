"""The model-check cache (F089, docs/sprints/F089.md section 2 and rev 2 items 5, 6, 7; ADR 0013).

`~/Library/Caches/handcuffs/model-checks.json` keeps, per (provider, model, sha256(base_url)[:16]), the
provider's image verdict (24 h) and the last latency probe (1 h). It never holds a URL, key or key env
name. Config overrides are never cached.

Trust: the same as routing.toml (our uid, not group- or world-writable; no HMAC). Vision refusal is a
capability check, not a safety boundary: the gate still decides every action. A cached verdict counts only
for the exact provider, model and base-URL hash. A timestamp more than SKEW_S in the future is stale. Any
wrong type, unknown value, extra field or duplicate entry means the whole cache is ignored. Reading never
raises and never creates anything; a write prunes stale entries, keeps the newest MAX_ENTRIES and replaces
the file atomically, and reports failure as False. File checks and the atomic write are `core.owned_file`
(F108): owner, mode and extended-ACL checks through descriptors, O_NOFOLLOW, a 0600 temp file in a 0700
folder, then renameat.
"""

import contextlib
import json
import math
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hc.core import owned_file
from hc.core.owned_file import FileAccess, Wording
from hc.providers.base import url_hash
from hc.providers.latency import OUTCOMES, ProbeResult
from hc.providers.routing_config import JobRoute
from hc.telemetry.timing import PROVIDERS, check_model

__all__ = ["DEFAULT_DIR", "LATENCY_TTL_S", "MAX_BYTES", "MAX_ENTRIES", "NAME", "SKEW_S", "VERDICT_TTL_S",
           "CheckCache", "RouteKey", "key_for"]  # fmt: skip

DEFAULT_DIR = Path.home() / "Library/Caches/handcuffs"
NAME = "model-checks.json"
VERDICT_TTL_S = 24 * 3600
LATENCY_TTL_S = 3600
SKEW_S = 300
MAX_ENTRIES = 64
MAX_BYTES = 64 * 1024
VERSION = 1
_HASH = re.compile(r"[0-9a-f]{16}")
_FIELDS = frozenset({"provider", "model", "url", "image", "checked_at", "ttft_ms", "total_ms", "outcome",
                     "probed_at"})  # fmt: skip
_WORDING = Wording(file="model-check cache", folder="model-check cache folder",
                   missing="no model-check cache",
                   symlink="model-check cache is a link", folder_symlink="model-check cache folder is a link",
                   unreadable="model-check cache unreadable", not_regular="model-check cache is not a file",
                   too_large="model-check cache too large", unwritable="model-check cache not writable",
                   unsynced="model-check cache not synced")  # fmt: skip


class _CacheProblem(Exception):
    """Raised by core.owned_file with a fixed message; always turned into "no cache" or False here."""


@dataclass(frozen=True, slots=True)
class RouteKey:
    provider: str
    model: str
    url: str  # sha256(base_url)[:16]


def key_for(route: JobRoute) -> RouteKey | None:
    config = route.adapter_config
    if config is None or route.model is None:
        return None
    return RouteKey(route.provider_name, route.model, url_hash(config.base_url))


@dataclass(slots=True)
class _Entry:
    image: bool | None = None
    checked_at: float | None = None
    latency: ProbeResult | None = None
    probed_at: float | None = None


class CheckCache:
    def __init__(self, directory: Path = DEFAULT_DIR, *, now: Callable[[], float],
                 uid: Callable[[], int] = os.getuid) -> None:  # fmt: skip
        self._dir = Path(directory)
        self._now = now
        self._access = FileAccess(uid=uid)

    def __repr__(self) -> str:
        return "CheckCache()"

    def image(self, key: RouteKey) -> bool | None:
        entry = self._read().get(key)
        if entry is None or entry.checked_at is None or not self._fresh(entry.checked_at, VERDICT_TTL_S):
            return None
        return entry.image

    def latency(self, key: RouteKey) -> ProbeResult | None:
        entry = self._read().get(key)
        if entry is None or entry.probed_at is None or not self._fresh(entry.probed_at, LATENCY_TTL_S):
            return None
        return entry.latency

    def save(self, *, images: Mapping[RouteKey, bool] | None = None,
             latencies: Mapping[RouteKey, ProbeResult] | None = None) -> bool:  # fmt: skip
        """Merge, prune, write atomically. False when the file couldn't be written (never raises OSError)."""
        now = self._now()
        entries = self._read()
        for key, image in (images or {}).items():
            entry = entries.setdefault(key, _Entry())
            entry.image, entry.checked_at = image, now
        for key, result in (latencies or {}).items():
            entry = entries.setdefault(key, _Entry())
            entry.latency, entry.probed_at = result, now
        data = json.dumps({"version": VERSION, "entries": self._kept(entries)}, sort_keys=True).encode()
        if len(data) > MAX_BYTES:
            return False
        try:
            self._write(data)
        except _CacheProblem, OSError:
            return False
        return True

    def _fresh(self, at: float, ttl: float) -> bool:
        age = self._now() - at
        return -SKEW_S <= age <= ttl

    def _kept(self, entries: dict[RouteKey, _Entry]) -> list[dict[str, Any]]:
        rows = []
        for key, entry in entries.items():
            if entry.checked_at is not None and not self._fresh(entry.checked_at, VERDICT_TTL_S):
                entry.image, entry.checked_at = None, None
            if entry.probed_at is not None and not self._fresh(entry.probed_at, LATENCY_TTL_S):
                entry.latency, entry.probed_at = None, None
            if entry.checked_at is not None or entry.probed_at is not None:
                rows.append((max(entry.checked_at or 0.0, entry.probed_at or 0.0), key, entry))
        rows.sort(key=lambda row: row[0], reverse=True)
        return [_row(key, entry) for _, key, entry in rows[:MAX_ENTRIES]]

    def _read(self) -> dict[RouteKey, _Entry]:
        raw = self._load()
        if raw is None:
            return {}
        parsed: dict[RouteKey, _Entry] | None = None
        with contextlib.suppress(ValueError, TypeError, RecursionError):
            parsed = _parse(json.loads(raw))
        return parsed or {}

    def _load(self) -> bytes | None:
        try:
            folder = owned_file.open_folder(self._dir, self._access, _WORDING, _CacheProblem)
        except _CacheProblem, OSError:
            return None
        try:
            return owned_file.read_in(folder, NAME, self._access, _WORDING, _CacheProblem, MAX_BYTES)
        except _CacheProblem, OSError:
            return None
        finally:
            os.close(folder)

    def _write(self, data: bytes) -> None:
        folder = owned_file.ensure_folder(self._dir, self._access, _WORDING, _CacheProblem)
        try:
            owned_file.write_atomic(folder, NAME, data, self._access, _WORDING, _CacheProblem)
        finally:
            os.close(folder)


def _number(value: object) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool):
        raise ValueError("bad number")
    if not math.isfinite(value) or value < 0:
        raise ValueError("bad number")
    return float(value)


def _optional(value: object) -> float | None:
    return None if value is None else _number(value)


def _parse(obj: object) -> dict[RouteKey, _Entry] | None:
    """Every entry, or None when anything at all is off (the whole cache is then ignored)."""
    if not isinstance(obj, dict) or set(obj) != {"version", "entries"} or obj["version"] != VERSION:
        return None
    rows = obj["entries"]
    if type(rows) is not list:
        return None
    out: dict[RouteKey, _Entry] = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != _FIELDS:
            return None
        key = _key(row)
        if key in out:
            return None
        out[key] = _entry(row)
    return out


def _key(row: dict[str, Any]) -> RouteKey:
    provider, model, url = row["provider"], row["model"], row["url"]
    if provider not in PROVIDERS or type(url) is not str or not _HASH.fullmatch(url):
        raise ValueError("bad key")
    check_model(model)
    return RouteKey(provider, model, url)


def _entry(row: dict[str, Any]) -> _Entry:
    image, checked_at = row["image"], _optional(row["checked_at"])
    if (image is not None and type(image) is not bool) or (image is None) != (checked_at is None):
        raise ValueError("bad verdict")
    outcome, probed_at = row["outcome"], _optional(row["probed_at"])
    ttft, total = _optional(row["ttft_ms"]), _optional(row["total_ms"])
    if outcome is None:
        if probed_at is not None or ttft is not None or total is not None:
            raise ValueError("bad latency")
        return _Entry(image, checked_at)
    if outcome not in OUTCOMES or probed_at is None or total is None:
        raise ValueError("bad latency")
    return _Entry(image, checked_at, ProbeResult(outcome, ttft, total), probed_at)


def _row(key: RouteKey, entry: _Entry) -> dict[str, Any]:
    latency = entry.latency
    return {"provider": key.provider, "model": key.model, "url": key.url, "image": entry.image,
            "checked_at": entry.checked_at, "outcome": latency.outcome if latency else None,
            "ttft_ms": latency.ttft_ms if latency else None,
            "total_ms": latency.total_ms if latency else None,
            "probed_at": entry.probed_at}  # fmt: skip
