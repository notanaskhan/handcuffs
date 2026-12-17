"""F095 section 5 and rev 2 item 6: no file, log, print, process or serialisation path in a speech module."""

import shutil
from pathlib import Path

import pytest

from guardrails.no_audio_io import SCOPE_FILES, scoped, violations

ROOT = Path(__file__).parents[2]


def test_clean_tree() -> None:
    assert violations(ROOT) == []


def test_scope_exists() -> None:
    assert all((ROOT / rel).exists() for rel in SCOPE_FILES)
    assert ROOT / "brain/hc/audio/stt.py" in scoped(ROOT)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "brain/hc", tmp_path / "brain/hc", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


PLANTED = [
    "import pickle\n", "import marshal\n", "from shelve import open as o\n", "import mmap\n",
    "import subprocess\n", "import tempfile\n", "import wave\n", "import logging\n",
    "from pathlib import Path\n",
    "def f(b):\n    open('x', 'wb').write(b)\n", "def f(b):\n    print(b)\n",
    "import os\ndef f(b):\n    os.write(1, b)\n", "import os\ndef f():\n    return os.open('x', 0)\n",
    "import os\ndef f():\n    return os.fdopen(3)\n", "import os\ndef f():\n    os.replace('a', 'b')\n",
    "import os\ndef f():\n    os.rename('a', 'b')\n", "import os\ndef f():\n    os.makedirs('a')\n",
    "import os\ndef f():\n    os.mkfifo('a')\n", "import sys\ndef f(b):\n    sys.stderr.write(b)\n",
    "def f(p, b):\n    p.write_bytes(b)\n", "def f(p, b):\n    p.write_text(b)\n",
    "def f(c, u, b):\n    return c.post(u, files={'file': b})\n",
    "def f(m):\n    return getattr(m, 'getLogger')('x')\n",
    # Security LOW 2: names imported from os/sys, module aliases, more os writers, __import__.
    "from os import write\n", "from os import fdopen as fd\n", "from sys import stderr\n",
    "import os as _o\ndef f(b):\n    _o.write(1, b)\n",
    "import sys as _s\ndef f(b):\n    _s.stdout.write(b)\n",
    "import os\ndef f(b):\n    os.pwrite(3, b, 0)\n", "import os\ndef f(b):\n    os.writev(3, [b])\n",
    "import os\ndef f():\n    os.sendfile(3, 4, 0, 1)\n", "def f():\n    return __import__('pickle')\n",
    "import os as _o\ndef f():\n    return getattr(_o, 'pwrite')\n",
    # Security re-check LOWs: dynamic module access and attribute lookups by string.
    "import importlib\ndef f(b):\n    importlib.import_module('os').write(1, b)\n",
    "import os\ndef f(b):\n    os.__dict__['write'](1, b)\n",
    "import sys\ndef f(b):\n    sys.modules['os'].write(1, b)\n",
    "import builtins\ndef f():\n    return builtins.open\n",
    "import operator\nimport os\ndef f(b):\n    operator.methodcaller('write', 1, b)(os)\n",
    "import operator\nimport os\ndef f():\n    return operator.attrgetter('write')(os)\n",
    "from operator import attrgetter\n",
    "import os\ndef f():\n    return os.__getattribute__('write')\n",
]  # fmt: skip


@pytest.mark.parametrize("rel", ["brain/hc/providers/stt_openai.py", "brain/hc/audio/stt.py",
                                 "brain/hc/providers/multipart.py"])  # fmt: skip
@pytest.mark.parametrize("source", PLANTED)
def test_planted_violations_are_found(tree: Path, rel: str, source: str) -> None:
    path = tree / rel
    path.write_text(path.read_text() + "\n" + source)
    assert any(v.startswith(f"{rel}:") for v in violations(tree))


def test_a_new_audio_module_is_in_scope(tree: Path) -> None:
    (tree / "brain/hc/audio/endpoint.py").write_text("import logging\n")
    assert any(v.startswith("brain/hc/audio/endpoint.py:") for v in violations(tree))
