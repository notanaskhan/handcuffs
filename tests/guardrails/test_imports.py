"""F008: import boundaries (docs/sprints/F008.md rev 2)."""

import re
import shutil
from pathlib import Path

import pytest

from guardrails.imports import parse_matrix, violations

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
PLAN = (ROOT / "docs/plan.md").read_text(encoding="utf-8")
FORMAT = re.compile(r"^brain/hc/\S+\.py:\d+: .+ Fix: .+")


def test_clean_tree_has_no_violations() -> None:
    assert violations(HC, PLAN) == []


def test_matrix_parsed_from_plan() -> None:
    m = parse_matrix(PLAN)
    assert len(m) == 19  # batch A added `entry` (the console script), F101 `app` (the app channel), vision `cu`
    assert m["app"] == {"core", "safety", "act", "session"} and "app" in m["cli"]  # F180 feed; F153 pop-up
    assert m["prompts"] == {"core", "observe", "lang"}
    assert m["core"] == {"core"}
    assert {"server", "cli"}.isdisjoint(m["session"])
    assert m["session"] >= {"core", "wire", "lang", "safety", "act", "agents", "prompts", "audio"}
    assert "providers" not in m["safety"]
    assert m["cli"] == {"core", "session", "server", "agents", "app"}  # F101: the app channel codec
    assert m["entry"] == {"core", "cli"}  # stdlib + cli only: nothing heavy before its try


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    copy = tmp_path / "hc"
    shutil.copytree(HC, copy, ignore=shutil.ignore_patterns("__pycache__"))
    for pkg in ("prompts", "safety", "session", "act", "agents", "providers", "server", "decide", "observe"):
        (copy / pkg).mkdir(exist_ok=True)
        (copy / pkg / "__init__.py").touch()
    return copy


def check(tree: Path, rel: str, source: str, plan: str = PLAN) -> list[str]:
    path = tree / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    found = violations(tree, plan)
    assert all(FORMAT.match(v) for v in found), found
    return [v for v in found if v.startswith(f"brain/hc/{rel}:")]


@pytest.mark.parametrize(
    "source",
    [
        "import hc.agents",
        "from hc import agents",
        "from .. import agents",
        "from ..agents import x",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import hc.agents",
        "def f():\n    import hc.agents",
    ],
)
def test_prompts_must_not_import_agents(tree: Path, source: str) -> None:
    found = check(tree, "prompts/builder.py", source)
    assert any("personality must not reach the planner prompt" in v for v in found), found


def test_safety_must_not_import_providers(tree: Path) -> None:
    found = check(tree, "safety/gate.py", "import hc.providers")
    assert any("decide interface" in v for v in found), found


def test_hard_rules_hold_even_if_the_plan_allows_them(tree: Path) -> None:
    doctored = PLAN.replace("| core, observe, lang |", "| core, observe, lang, agents |").replace(
        "| core, lang, observe, decide (interface) |", "| core, lang, observe, decide, providers |"
    )
    assert parse_matrix(doctored)["prompts"] >= {"agents"} and "providers" in parse_matrix(doctored)["safety"]
    assert check(tree, "prompts/builder.py", "import hc.agents", doctored)
    assert check(tree, "safety/gate.py", "import hc.providers", doctored)


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("wire/x.py", "import hc.lang"),
        ("session/x.py", "import hc.server"),
        ("core/x.py", "import hc.wire"),
        ("__init__.py", "import hc.core"),
    ],
)
def test_plain_matrix_edges(tree: Path, rel: str, source: str) -> None:
    assert check(tree, rel, source)


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("lang/x.py", "from hc.core import action"),
        ("cli.py", "from hc import __version__\nimport hc.session"),
        ("prompts/x.py", "from importlib import resources\nimport importlib.metadata"),
        ("lang/y.py", "from urllib.parse import quote\nimport urllib.parse"),
    ],
)
def test_allowed_imports_pass(tree: Path, rel: str, source: str) -> None:
    assert check(tree, rel, source) == []


@pytest.mark.parametrize(
    ("source", "phrase"),
    [
        ("import httpx", "only hc.providers makes HTTP calls"),
        ("import socket", "only hc.server may"),
        ("import ssl", "only hc.server may"),
        ("import urllib.request", "only hc.server may"),
        ("import smtplib", "only hc.server may"),
        ("import webbrowser", "only hc.server may"),
        ("import _socket", "only hc.server may"),
        ("import asyncio\nasyncio.open_connection('x', 1)", "only hc.server may"),
        ("from asyncio import open_connection", "only hc.server may"),
        ("def f(loop):\n    loop.create_datagram_endpoint(None)", "only hc.server may"),
        ("import importlib\nimportlib.import_module('hc.agents')", "bypasses this check"),
        ("from importlib import import_module", "bypasses this check"),
        ("__import__('hc.agents')", "dynamically"),
        ("exec('import hc.agents')", "dynamically"),
        ("eval('1')", "dynamically"),
        ("import runpy", "dynamically"),
        ("import pkgutil", "dynamically"),
        ("import sys\nsys.modules['x']", "sys.modules"),
        ("import requests", "third-party"),
        ("import pydantic", "third-party"),
    ],
)
def test_network_dynamic_and_third_party(tree: Path, source: str, phrase: str) -> None:
    found = check(tree, "lang/bad.py", source)
    assert any(phrase in v for v in found), found


def test_socket_is_fine_in_server_and_httpx_in_providers(tree: Path) -> None:
    assert check(tree, "server/unix.py", "import socket\nimport asyncio\nasyncio.start_unix_server") == []
    assert check(tree, "providers/http.py", "import httpx") == []


def test_unknown_package_and_syntax_error(tree: Path) -> None:
    assert any("not in plan.md 2.1" in v for v in check(tree, "foo/__init__.py", "x = 1"))
    assert any("syntax error" in v for v in check(tree, "lang/broken.py", "def (:"))


# --- evaluator round 1 bypasses ------------------------------------------------------------------------


def test_namespace_package_without_init_still_counts(tree: Path) -> None:
    (tree / "agents" / "__init__.py").unlink()
    (tree / "agents" / "persona.py").write_text("X = 1\n")
    found = check(tree, "prompts/builder.py", "import hc.agents.persona")
    assert any("personality must not reach" in v for v in found), found
    assert any("without __init__.py" in v for v in violations(tree, PLAN))


@pytest.mark.parametrize(
    "source",
    [
        "import hc\nhc.agents.persona",
        "import hc.core\nhc.agents",
        "import hc as h\nh.agents",
        "import hc\ngetattr(hc, 'agents')",
        "import hc\nvars(hc)['agents']",
    ],
)
def test_attribute_and_getattr_routes_to_agents(tree: Path, source: str) -> None:
    found = check(tree, "prompts/builder.py", source)
    assert any("personality must not reach" in v for v in found), found


def test_star_import_from_hc_is_a_violation(tree: Path) -> None:
    assert any("star import" in v for v in check(tree, "lang/x.py", "from hc.core import *"))


@pytest.mark.parametrize(
    "source",
    [
        "import builtins\nbuiltins.__import__('socket')",
        "from builtins import exec as run",
        "__builtins__['__import__']('socket')",
        "import builtins\nbuiltins.compile('1', 'x', 'eval')",
        "from sys import modules",
        "import sys\ngetattr(sys, 'modules')",
        "from importlib.metadata import entry_points",
        "import ctypes",
        "import os\nos.system('curl x')",
        "from os import popen",
        "import subprocess",
    ],
)
def test_dynamic_loading_and_spawning_routes(tree: Path, source: str) -> None:
    assert check(tree, "lang/bad.py", source), source


@pytest.mark.parametrize(
    "source",
    [
        "from asyncio.streams import open_connection",
        "import asyncio\ngetattr(asyncio, 'open_connection')",
        "import multiprocessing.connection",
        "from multiprocessing import connection",
    ],
)
def test_network_routes(tree: Path, source: str) -> None:
    assert any("only hc.server may" in v for v in check(tree, "lang/bad.py", source)), source


def test_subprocess_is_allowed_in_cli_only(tree: Path) -> None:
    assert check(tree, "cli.py", "import subprocess") == []
    assert check(tree, "session/x.py", "import subprocess")


# --- evaluator round 2 ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "import sys as s\ns.modules['x']",
        "import os as o\no.system('x')",
        "import os as o\no.popen('x')",
        "import os as o\no.execv('x', [])",
        "import sys\nsys.__dict__['modules']",
        "globals()['__builtins__']",
        "locals()",
        "import pickle",
        "import marshal",
    ],
)
def test_aliased_modules_and_dict_access(tree: Path, source: str) -> None:
    assert check(tree, "lang/bad.py", source), source


def test_ctypes_only_in_the_acl_reader(tree: Path) -> None:
    """F088 security review: one module may call libSystem's ACL functions; ctypes stays banned elsewhere."""
    assert not check(tree, "core/fs_acl.py", "import ctypes\n")
    assert check(tree, "providers/routing_file.py", "import ctypes\n")
    assert check(tree, "core/fs_acl.py", "import ctypes.util\n")
    assert check(tree, "core/fs_acl.py", "import pickle\n")


@pytest.mark.parametrize("source", ["import ctypes\n", "from ctypes import CDLL\n", "import ctypes.util\n"])
def test_ctypes_also_allowed_in_the_kernel_process_reader_only(tree: Path, source: str) -> None:
    """F179 (a): core/proc_path.py is the one new ctypes user; a planted import anywhere else still fails."""
    assert not check(tree, "core/proc_path.py", "import ctypes\n")
    assert check(tree, "session/planted.py", source)
    assert check(tree, "cli/host.py", source)
