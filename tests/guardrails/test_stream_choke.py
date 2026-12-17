"""F089 rev 2 item 3: no provider `.stream(` outside stream_turn except the reasoned allowlist."""

import shutil
from pathlib import Path

import pytest

from guardrails.stream_choke import ALLOWED, stale, violations

ROOT = Path(__file__).parents[2]


def test_clean_tree() -> None:
    assert violations(ROOT) == []


def test_no_stale_entries() -> None:
    assert stale(ROOT) == []


def test_every_entry_has_a_reason() -> None:
    assert all(reason.strip() for reason in ALLOWED.values())


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for part in ("brain/hc", "bench"):
        shutil.copytree(ROOT / part, tmp_path / part, ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("brain/hc/session/run_once.py", "async def f(provider, r):\n    return provider.stream(r)\n"),
        ("brain/hc/session/x.py", "def f(p, r):\n    return p.stream(r)\n"),
        ("brain/hc/providers/probe.py", "def f(provider, r):\n    return provider.stream(r)\n"),
        ("brain/hc/session/x.py", "def f(p):\n    return getattr(p, 'stream')\n"),
        ("brain/hc/session/x.py", "def f(p):\n    return getattr(p, 'stream', None)\n"),
        ("bench/other.py", "def f(provider, r):\n    return provider.stream(r)\n"),
        # F089 security LOW 3: an alias is a load, not a call; an allowlisted receiver in another function.
        ("brain/hc/session/x.py", "def f(provider):\n    s = provider.stream\n    return s\n"),
        ("brain/hc/providers/run.py", "def other(provider, r):\n    return provider.stream(r)\n"),
        (
            "brain/hc/providers/run.py",
            "async def other(provider, r):\n    s = provider.stream\n    return s(r)\n",
        ),
        ("brain/hc/providers/anthropic.py", "def f(self, r):\n    return self._core.stream(r)\n"),
        ("brain/hc/providers/base.py", "def f(provider):\n    return getattr(provider, 'stream')\n"),
    ],
)
def test_planted_violations_are_found(tree: Path, rel: str, source: str) -> None:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(path.read_text() + "\n" + source if path.exists() else source)
    assert any(v.startswith(f"{rel}:") for v in violations(tree))


def test_removed_allowed_call_is_stale(tree: Path) -> None:
    bench = tree / "bench/launchbench/rows_warm.py"
    bench.write_text(bench.read_text().replace("provider.stream(", "provider.other("))
    assert any("bench/launchbench/rows_warm.py" in s for s in stale(tree))
