"""F089 evaluator delta: `hc run` (session/ and cli/ outside hc check) never imports or names the probe."""

import shutil
from pathlib import Path

import pytest

from guardrails.no_probe import violations

ROOT = Path(__file__).parents[2]


def test_clean_tree() -> None:
    assert violations(ROOT) == []


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "brain/hc", tmp_path / "brain/hc", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("brain/hc/session/run_once.py", "from hc.providers.probe import probe_latency\n"),
        ("brain/hc/session/run_once.py", "from hc.providers.probe import slow_warning\n"),
        ("brain/hc/session/planner_route.py", "import hc.providers.probe\n"),
        ("brain/hc/session/planner_route.py", "from hc.providers import probe\n"),
        ("brain/hc/cli/run_cmd.py", "def f(m):\n    return m.probe_latency\n"),
        ("brain/hc/session/x.py", "def f(m):\n    return getattr(m, 'probe_latency')\n"),
        ("brain/hc/session/x.py", "import importlib\nm = importlib.import_module('hc.providers.probe')\n"),
    ],
)
def test_planted_cases_are_found(tree: Path, rel: str, source: str) -> None:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((path.read_text() + "\n" if path.exists() else "") + source)
    assert any(v.startswith(f"{rel}:") for v in violations(tree))


def test_hc_check_files_may_probe(tree: Path) -> None:
    for rel in ("brain/hc/session/check_once.py", "brain/hc/cli/check_cmd.py"):
        path = tree / rel
        path.write_text(path.read_text() + "\nfrom hc.providers.probe import probe_latency\n")
    assert violations(tree) == []


# --- F095: no speech-to-text in hc run or hc check ---


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("brain/hc/session/run_once.py", "from hc.audio.stt import transcribe_utterance\n"),
        ("brain/hc/session/run_once.py", "import hc.audio.stt\n"),
        ("brain/hc/session/planner_route.py", "from hc import audio\n"),
        ("brain/hc/session/check_once.py", "from hc.audio import stt\n"),
        ("brain/hc/cli/check_cmd.py", "def f(p, r):\n    return p.transcribe(r)\n"),
        ("brain/hc/cli/run_cmd.py", "def f(m):\n    return getattr(m, 'transcribe_utterance')\n"),
        ("brain/hc/session/x.py", "import importlib\nm = importlib.import_module('hc.audio.stt')\n"),
    ],
)
def test_planted_speech_cases_are_found(tree: Path, rel: str, source: str) -> None:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((path.read_text() + "\n" if path.exists() else "") + source)
    assert any(v.startswith(f"{rel}:") and "speech-to-text" in v for v in violations(tree))
