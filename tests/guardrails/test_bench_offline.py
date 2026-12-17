"""F139 guardrail: the bench stays offline and keyless. An AST scan of bench/ refuses:
- importing secrets, keyring, subprocess, urllib.request, http.client or importlib, and any `__import__` call;
- `ctypes` anywhere but bench/launchbench/machine.py (sysctlbyname for the machine line);
- reading the environment: `os.environ`, `os.getenv`, `from os import environ/getenv`,
  `getattr(os, "environ")`.
Known limits (as the other AST guardrails): aliasing through containers isn't traced; review catches it.
"""

import ast
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
FORBIDDEN = ("hc.agents.secrets", "keyring", "subprocess", "urllib.request", "http.client", "importlib")
CTYPES_OK = frozenset({"bench/launchbench/machine.py"})
ENV_NAMES = frozenset({"environ", "getenv", "environb", "getenvb"})
FIX = "Fix: the bench runs on fakes only (docs/sprints/F139.md, Guardrails)"


def _module_hits(name: str, rel: str) -> str | None:
    if any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN):
        return f"imports {name}"
    if (name == "ctypes" or name.startswith("ctypes.")) and rel not in CTYPES_OK:
        return "imports ctypes outside machine.py"
    return None


def _node_hits(node: ast.AST, rel: str) -> list[str]:
    found: list[str] = []
    if isinstance(node, ast.Import):
        found += [hit for alias in node.names if (hit := _module_hits(alias.name, rel))]
    elif isinstance(node, ast.ImportFrom):
        module = node.module or ""
        hit = _module_hits(module, rel)
        found += [hit] if hit else []
        found += [f"imports {alias.name} from os" for alias in node.names if module == "os"
                  and alias.name in ENV_NAMES]  # fmt: skip
        found += [f"imports {module}.{a.name}" for a in node.names if _module_hits(f"{module}.{a.name}", rel)
                  and not hit]  # fmt: skip
    elif isinstance(node, ast.Attribute) and node.attr in ENV_NAMES:
        found.append(f"reads {ast.unparse(node)}")
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id == "__import__":
            found.append("calls __import__")
        elif (node.func.id == "getattr" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
              and node.args[1].value in ENV_NAMES):  # fmt: skip
            found.append(f"getattr reads {node.args[1].value}")
    return found


def violations(root: Path) -> list[str]:
    out = []
    for path in sorted((root / "bench").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            out += [f"{rel}:{getattr(node, 'lineno', 0)}: {hit}. {FIX}" for hit in _node_hits(node, rel)]
    return out


def test_bench_is_clean() -> None:
    assert violations(ROOT) == []


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    shutil.copytree(
        ROOT / "bench", tmp_path / "bench", ignore=shutil.ignore_patterns("results", "__pycache__")
    )
    return tmp_path


PLANTS = [
    "import subprocess\n", "import keyring\n", "from urllib import request\n", "import urllib.request\n",
    "import http.client\n", "from hc.agents import secrets\n", "import hc.agents.secrets\n",
    "import importlib\n", "from importlib import import_module\n", "m = __import__('socket')\n",
    "import ctypes\n", "from ctypes import CDLL\n", "import os\nk = os.environ\n",
    "import os\nk = os.getenv('X')\n",
    "from os import environ\n", "from os import getenv\n", "import os\nk = getattr(os, 'environ')\n",
    "import os\nk = getattr(os, 'getenv')\n",
]  # fmt: skip


@pytest.mark.parametrize("source", PLANTS)
def test_each_planted_violation_is_found_once(tree: Path, source: str) -> None:
    (tree / "bench/launchbench/planted.py").write_text(source, encoding="utf-8")
    found = [v for v in violations(tree) if v.startswith("bench/launchbench/planted.py:")]
    assert len(found) == 1, found


def test_ctypes_is_allowed_in_machine_only(tree: Path) -> None:
    assert not [v for v in violations(tree) if "machine.py" in v]
