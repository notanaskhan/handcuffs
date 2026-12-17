"""F095 section 7: no STT adapter `.transcribe` outside transcribe_utterance except the reasoned allowlist."""

import shutil
from pathlib import Path

import pytest

from guardrails.stt_choke import ALLOWED, private_violations, stale, violations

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
        ("brain/hc/session/x.py", "async def f(provider, r):\n    return await provider.transcribe(r)\n"),
        ("brain/hc/audio/other.py", "def f(p):\n    t = p.transcribe\n    return t\n"),
        ("brain/hc/audio/stt.py", "async def other(provider, r):\n    return await provider.transcribe(r)\n"),
        ("brain/hc/providers/x.py", "def f(p):\n    return getattr(p, 'transcribe')\n"),
        ("bench/other.py", "async def f(stt, r):\n    return await stt.provider.transcribe(r)\n"),
    ],
)
def test_planted_violations_are_found(tree: Path, rel: str, source: str) -> None:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(path.read_text() + "\n" + source if path.exists() else source)
    assert any(v.startswith(f"{rel}:") for v in violations(tree))


def test_removed_allowed_call_is_stale(tree: Path) -> None:
    stt = tree / "brain/hc/audio/stt.py"
    stt.write_text(stt.read_text().replace("provider.transcribe(", "provider.other("))
    assert any("brain/hc/audio/stt.py" in s for s in stale(tree))


# Security review MEDIUM: an adapter's private methods skip transcribe_utterance's checks.
@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("brain/hc/session/x.py", "async def f(p, req):\n    return await p._call(req)\n"),
        ("brain/hc/session/x.py", "async def f(route, req):\n    return await route.provider._call(req)\n"),
        ("brain/hc/audio/x.py", "async def f(stt, c, h, b):\n    return await stt.provider._send(c, h, b)\n"),
        ("brain/hc/audio/stt.py", "def f(p):\n    return getattr(p, '_call')\n"),
        ("bench/x.py", "def f(p):\n    return getattr(p, '_send', None)\n"),
        ("brain/hc/providers/x.py", "def f(p):\n    c = p._call\n    return c\n"),
        # Security re-check LOWs: names as strings, and a `self` that isn't a method's own first parameter.
        (
            "brain/hc/session/x.py",
            "import operator\nasync def f(p, req):\n    return await operator.attrgetter('_call')(p)(req)\n",
        ),
        (
            "brain/hc/session/x.py",
            "import operator\nasync def f(p, req):\n"
            "    return await operator.methodcaller('transcribe', req)(p)\n",
        ),
        (
            "brain/hc/session/x.py",
            "async def f(p, req):\n    return await p.__getattribute__('_call')(req)\n",
        ),
        (
            "brain/hc/session/x.py",
            "async def f(router, req):\n    self = router.stt().provider\n    return await self._call(req)\n",
        ),
        (
            "brain/hc/session/x.py",
            "class C:\n    async def f(self, router, req):\n        self = router.stt().provider\n"
            "        return await self._call(req)\n",
        ),
        (
            "brain/hc/session/x.py",
            "class C:\n    async def f(this, self, req):\n        return await self._send(req)\n",
        ),
        ("brain/hc/session/x.py", "def f(p):\n    return getattr(p, 'transcribe')\n"),
    ],
)
def test_planted_private_method_loads_are_found(tree: Path, rel: str, source: str) -> None:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(path.read_text() + "\n" + source if path.exists() else source)
    assert any(v.startswith(f"{rel}:") for v in private_violations(tree))


def test_private_methods_clean_tree() -> None:
    assert private_violations(ROOT) == []


def test_a_methods_own_self_is_still_allowed(tree: Path) -> None:
    path = tree / "brain/hc/session/x.py"
    path.write_text("class C:\n    async def f(self, req):\n        return await self._send(req)\n")
    assert not any(v.startswith("brain/hc/session/x.py:") for v in private_violations(tree))
