"""F089: the model-check cache (contract section 2; rev 2 items 5, 6, 14). Trusted like routing.toml (our
uid, not group- or world-writable); anything odd means no cache, never an error."""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from hc.providers import check_cache
from hc.providers.check_cache import (
    LATENCY_TTL_S,
    MAX_BYTES,
    SKEW_S,
    VERDICT_TTL_S,
    CheckCache,
    RouteKey,
    key_for,
)
from hc.providers.probe import ProbeResult
from unit.providers.check_helpers import DUMMY_KEY, KEY_ENVS, URLS, config

NOW = 1_800_000_000.0


class Now:
    def __init__(self, value: float = NOW) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value


def make(tmp: Path, now: Now | None = None, **kwargs: Any) -> CheckCache:
    return CheckCache(tmp / "handcuffs", now=now or Now(), **kwargs)


def path(tmp: Path) -> Path:
    return tmp / "handcuffs" / "model-checks.json"


KEY = RouteKey("anthropic", "fake-claude-model", "0123456789abcdef")
SLOW = ProbeResult("ok", 5000.0, 5200.0)


def test_key_for_hashes_the_base_url_and_drops_it() -> None:
    route = config("anthropic").route("planner")
    key = key_for(route)  # type: ignore[arg-type]
    assert key is not None
    assert (key.provider, key.model, len(key.url)) == ("anthropic", "fake-claude-model", 16)
    other = key_for(config("anthropic", base_url="https://api.anthropic.com/", allow_custom_host=True)
                    .route("planner"))  # type: ignore[union-attr, arg-type]  # fmt: skip
    assert other is not None and other.url != key.url


def test_round_trip(tmp_path: Path) -> None:
    cache = make(tmp_path)
    assert cache.save(images={KEY: True}, latencies={KEY: SLOW})
    again = make(tmp_path)
    assert again.image(KEY) is True
    assert again.latency(KEY) == SLOW
    other = RouteKey("anthropic", "fake-claude-model", "fedcba9876543210")
    assert again.image(other) is None and again.latency(other) is None


def test_file_and_dir_modes(tmp_path: Path) -> None:
    make(tmp_path).save(images={KEY: False})
    assert (path(tmp_path).stat().st_mode & 0o777) == 0o600
    assert (path(tmp_path).parent.stat().st_mode & 0o777) == 0o700


@pytest.mark.parametrize(
    ("age", "fresh_image", "fresh_latency"),
    [
        (0, True, True),
        (LATENCY_TTL_S - 60, True, True),
        (LATENCY_TTL_S + 60, True, False),
        (VERDICT_TTL_S - 60, True, False),
        (VERDICT_TTL_S + 60, False, False),
        (-(SKEW_S - 10), True, True),  # a little in the future: clock skew
        (-(SKEW_S + 10), False, False),  # beyond the skew limit: stale
    ],
)
def test_ttl_and_skew(tmp_path: Path, age: float, fresh_image: bool, fresh_latency: bool) -> None:
    now = Now()
    make(tmp_path, now).save(images={KEY: True}, latencies={KEY: SLOW})
    now.value = NOW + age
    cache = make(tmp_path, now)
    assert (cache.image(KEY) is True) is fresh_image
    assert (cache.latency(KEY) == SLOW) is fresh_latency


def test_ttls() -> None:
    assert (VERDICT_TTL_S, LATENCY_TTL_S, SKEW_S) == (24 * 3600, 3600, 300)


def write_raw(tmp: Path, obj: object) -> None:
    make(tmp).save(images={KEY: True})  # creates the dir and a valid file with the right modes
    path(tmp).write_text(json.dumps(obj))


def valid_entry(**changes: object) -> dict[str, object]:
    entry = {"provider": "anthropic", "model": "fake-claude-model", "url": "0123456789abcdef", "image": True,
             "checked_at": NOW, "ttft_ms": 5000.0, "total_ms": 5200.0, "outcome": "ok",
             "probed_at": NOW}  # fmt: skip
    entry.update(changes)
    return entry


def test_valid_raw_file_reads(tmp_path: Path) -> None:
    write_raw(tmp_path, {"version": 1, "entries": [valid_entry()]})
    assert make(tmp_path).image(KEY) is True


@pytest.mark.parametrize(
    "obj",
    [
        {"version": 1, "entries": [valid_entry(image="yes")]},
        {"version": 1, "entries": [valid_entry(image=1)]},
        {"version": 1, "entries": [valid_entry(ttft_ms="5")]},
        {"version": 1, "entries": [valid_entry(total_ms=True)]},
        {"version": 1, "entries": [valid_entry(total_ms=-1.0)]},
        {"version": 1, "entries": [valid_entry(outcome="fast")]},
        {"version": 1, "entries": [valid_entry(provider="evil")]},
        {"version": 1, "entries": [valid_entry(model="https://x/y")]},
        {"version": 1, "entries": [valid_entry(url="not-a-hash")]},
        {"version": 1, "entries": [{**valid_entry(), "extra": 1}]},
        {"version": 1, "entries": [valid_entry(), valid_entry(model="other")], "extra": True},
        {"version": 1, "entries": [valid_entry(), valid_entry()]},  # duplicate key
        {"version": 2, "entries": []},
        {"version": 1, "entries": {}},
        {"version": 1, "entries": ["x"]},
        [valid_entry()],
    ],
)
def test_any_bad_field_ignores_the_whole_cache(tmp_path: Path, obj: object) -> None:
    good = valid_entry(model="other-model")
    if isinstance(obj, dict) and isinstance(obj.get("entries"), list):
        obj = {**obj, "entries": [good, *obj["entries"]]}
    write_raw(tmp_path, obj)
    cache = make(tmp_path)
    assert cache.image(RouteKey("anthropic", "other-model", "0123456789abcdef")) is None
    assert cache.image(KEY) is None


def test_corrupt_json_is_no_cache(tmp_path: Path) -> None:
    make(tmp_path).save(images={KEY: True})
    path(tmp_path).write_bytes(b"{not json")
    assert make(tmp_path).image(KEY) is None


def test_symlink_is_no_cache(tmp_path: Path) -> None:
    make(tmp_path).save(images={KEY: True})
    real = tmp_path / "elsewhere.json"
    path(tmp_path).rename(real)
    path(tmp_path).symlink_to(real)
    assert make(tmp_path).image(KEY) is None


def test_group_writable_file_is_no_cache(tmp_path: Path) -> None:
    make(tmp_path).save(images={KEY: True})
    path(tmp_path).chmod(0o620)
    assert make(tmp_path).image(KEY) is None


def test_group_writable_dir_is_no_cache(tmp_path: Path) -> None:
    make(tmp_path).save(images={KEY: True})
    path(tmp_path).parent.chmod(0o770)
    assert make(tmp_path).image(KEY) is None


def test_other_owner_is_no_cache(tmp_path: Path) -> None:
    make(tmp_path).save(images={KEY: True})
    assert make(tmp_path, uid=lambda: os.getuid() + 1).image(KEY) is None


def test_oversized_file_is_no_cache(tmp_path: Path) -> None:
    write_raw(tmp_path, {"version": 1, "entries": [valid_entry()], "pad": "x" * (MAX_BYTES + 1024)})
    assert make(tmp_path).image(KEY) is None


def test_missing_dir_is_no_cache_and_not_created(tmp_path: Path) -> None:
    assert make(tmp_path).image(KEY) is None
    assert not (tmp_path / "handcuffs").exists()


def test_many_models_stay_under_the_size_cap(tmp_path: Path) -> None:
    now = Now()
    cache = make(tmp_path, now)
    for i in range(500):
        now.value = NOW + i
        model = f"vendor/model-{i:04d}" + "-ab" * 23  # long, but not key-shaped
        assert cache.save(images={RouteKey("openrouter", model, f"{i:016x}"): True},
                          latencies={RouteKey("openrouter", model, f"{i:016x}"): SLOW})  # fmt: skip
    size = path(tmp_path).stat().st_size
    assert size <= MAX_BYTES
    data = json.loads(path(tmp_path).read_text())
    assert len(data["entries"]) == check_cache.MAX_ENTRIES
    newest = RouteKey("openrouter", "vendor/model-0499" + "-ab" * 23, f"{499:016x}")
    assert make(tmp_path, now).image(newest) is True


def test_write_prunes_stale_entries(tmp_path: Path) -> None:
    now = Now()
    make(tmp_path, now).save(images={KEY: True})
    now.value = NOW + VERDICT_TTL_S + 1
    other = RouteKey("gemini", "fake-gemini-model", "fedcba9876543210")
    make(tmp_path, now).save(images={other: False})
    data = json.loads(path(tmp_path).read_text())
    assert [e["model"] for e in data["entries"]] == ["fake-gemini-model"]


def test_write_failure_returns_false_and_leaves_no_temp(tmp_path: Path) -> None:
    (tmp_path / "handcuffs").mkdir(mode=0o700)
    (tmp_path / "handcuffs" / "model-checks.json").mkdir()  # a directory where the file should go
    assert make(tmp_path).save(images={KEY: True}) is False
    assert [p.name for p in (tmp_path / "handcuffs").iterdir()] == ["model-checks.json"]


def test_no_url_key_or_key_env_in_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(KEY_ENVS["anthropic"], DUMMY_KEY)
    route = config("anthropic").route("planner")
    key = key_for(route)  # type: ignore[arg-type]
    assert key is not None
    make(tmp_path).save(images={key: True}, latencies={key: SLOW})
    raw = path(tmp_path).read_text()
    for secret in (DUMMY_KEY, KEY_ENVS["anthropic"], URLS["anthropic"], "api.anthropic.com"):
        assert secret not in raw
