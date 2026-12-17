"""F165 test step 4: no AppleScript and no settings writes in `make demo` (grep guard), and no way to run
a program other than through `apps.py` (docs/sprints/F165.md §3.6, §4)."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
PACKAGE = ROOT / "brain/hc/cli/demo"
WORDS = [
    "osascript", "applescript", "nsapplescript", "tell application", "-l javascript", "jxa",
    "defaults write", "defaults delete", "defaults import", "plistbuddy", "cfpreferences",
    "nsuserdefaults", "plistlib", "killall", "pkill", "os.kill",
]  # fmt: skip
OS_BANNED = re.compile(r"(system|popen|exec\w*|spawn\w*|fork\w*|posix_spawn\w*|kill\w*)")
MODULES_BANNED = {"pty", "ctypes", "signal", "plistlib", "multiprocessing", "pexpect"}
RUNNER = "apps.py"


def text_problems(text: str, name: str) -> list[str]:
    low = text.lower()
    return [f"{name}: '{w}' is not allowed in make demo (no AppleScript, no settings writes, no kills)"
            for w in WORDS if w in low]  # fmt: skip


def ast_problems(source: str, name: str) -> list[str]:
    problems: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import | ast.ImportFrom):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for mod in mods:
                top = mod.split(".")[0]
                if top in MODULES_BANNED:
                    problems.append(f"{name}: imports {mod}")
                if top == "subprocess" and name != RUNNER:
                    problems.append(f"{name}: only {RUNNER} may import subprocess")
            if isinstance(node, ast.ImportFrom) and node.module == "os":
                problems += [
                    f"{name}: from os import {a.name}" for a in node.names if OS_BANNED.fullmatch(a.name)
                ]
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            owner, attr = node.value.id, node.attr
            if owner == "os" and OS_BANNED.fullmatch(attr):
                problems.append(f"{name}: os.{attr} runs or signals programs")
            if owner == "asyncio" and attr.startswith("create_subprocess"):
                problems.append(f"{name}: asyncio.{attr}")
        if isinstance(node, ast.Call) and any(k.arg == "shell" for k in node.keywords):
            problems.append(f"{name}: shell= is not allowed")
    return problems


def _makefile_recipes() -> str:
    lines = (ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    keep, inside = [], False
    for line in lines:
        if re.match(r"^(demo|demo-clean):", line) or line.startswith("DEMO_LIVE"):
            inside = True
            keep.append(line)
        elif inside and line.startswith("\t"):
            keep.append(line)
        else:
            inside = False
    return "\n".join(keep)


def test_demo_sources_are_clean() -> None:
    files = sorted(PACKAGE.glob("*.py"))
    assert {p.name for p in files} >= {"cli.py", "apps.py", "layout.py", "manifest.py", "fsops.py", "plan.py"}
    problems = []
    for path in files:
        source = path.read_text(encoding="utf-8")
        problems += text_problems(source, path.name) + ast_problems(source, path.name)
    recipes = _makefile_recipes()
    assert "hc.cli.demo reset" in recipes and "hc.cli.demo clean" in recipes
    problems += text_problems(recipes, "Makefile")
    assert problems == []


@pytest.mark.parametrize(
    "planted",
    [
        'X = "osascript -e beep"', "# tell application \"Notes\"", 'B = "defaults write x"',
        "import plistlib", 'C = "/usr/bin/PlistBuddy"', "os.kill(1, 9)", 'D = "killall Chrome"',
    ],
)  # fmt: skip
def test_text_guard_catches_planted(planted: str) -> None:
    assert text_problems(planted, "x.py") or ast_problems(planted, "x.py")


@pytest.mark.parametrize(
    "planted",
    [
        "import os\nos.system('x')", "import os\nos.popen('x')", "import os\nos.execv('/bin/x', [])",
        "import os\nos.spawnl(0, 'x')", "import os\nos.posix_spawn('x', [], {})", "import os\nos.fork()",
        "from os import system", "import pty", "import ctypes",
        "import asyncio\nasyncio.create_subprocess_exec('x')",
        "import subprocess", "from subprocess import run", "run(['x'], shell=True)",
    ],
)  # fmt: skip
def test_ast_guard_catches_planted(planted: str) -> None:
    assert ast_problems(planted, "plan.py")


def test_runner_module_may_import_subprocess_but_not_use_a_shell() -> None:
    assert ast_problems("import subprocess\nsubprocess.run(['x'])", RUNNER) == []
    assert ast_problems("import subprocess\nsubprocess.run('x', shell=True)", RUNNER)
