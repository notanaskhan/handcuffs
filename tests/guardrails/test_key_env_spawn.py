"""F107 G-K7 on the real tree, with planted meta tests (guardrails/key_env_spawn.py, Rev 2 R9)."""

import re
from pathlib import Path

import pytest

from guardrails.key_env_spawn import closure, violations

HC = Path(__file__).parents[2] / "brain/hc"
FORMAT = re.compile(r"^brain/hc/\S+\.py:\d+: G-K7 .+ Fix: .+")


def test_real_tree_is_clean() -> None:
    assert violations(HC) == []


def test_the_closure_is_the_session_path() -> None:
    modules = closure(HC)
    assert {"cli/session_cmd.py", "cli/spawn.py", "cli/link.py"} <= set(modules)
    assert len(modules) > 20  # the walk follows imports, not just the root
    assert "cli/demo/apps.py" not in modules and "cli/hygiene/gitproc.py" not in modules


def tree(tmp_path: Path, files: dict[str, str]) -> Path:
    base = {
        "__init__.py": "",
        "cli/__init__.py": "",
        "cli/session_cmd.py": "import hc.cli.spawn\nimport hc.cli.extra\n",
        "cli/spawn.py": "import subprocess\ndef s(env):\n    return subprocess.Popen(['c'], env=env)\n",
        "cli/extra.py": "",
    }
    for rel, source in (base | files).items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    return tmp_path


def test_the_minimal_planted_tree_is_clean(tmp_path: Path) -> None:
    assert violations(tree(tmp_path, {})) == []


@pytest.mark.parametrize(
    ("files", "needle"),
    [
        ({"cli/extra.py": "import subprocess\nsubprocess.run(['x'])\n"}, "subprocess.run"),
        ({"cli/extra.py": "from subprocess import check_output as co\nco(['git'])\n"},
         "subprocess.check_output"),
        ({"cli/extra.py": "import os\nos.system('x')\n"}, "os.system"),
        ({"cli/extra.py": "import os\nos.execve('/bin/x', [], {})\n"}, "os.execve"),
        ({"cli/extra.py": "import asyncio\nasyncio.create_subprocess_exec('x')\n"}, "create_subprocess_exec"),
        ({"cli/extra.py": "import pty\npty.spawn('x')\n"}, "pty.spawn"),
        ({"cli/spawn.py": "import subprocess\nsubprocess.Popen(['c'])\n"}, "without env="),
        ({"cli/spawn.py": "import os, subprocess\nsubprocess.Popen(['c'], env=os.environ)\n"}, "own environ"),
        ({"cli/spawn.py": "import os, subprocess\nsubprocess.Popen(['c'], env=dict(os.environ))\n"},
         "own environ"),
        ({"cli/extra.py": "import hc.cli.demo.apps\n", "cli/demo/__init__.py": "", "cli/demo/apps.py": ""},
         "reachable"),
        ({"cli/extra.py": "from hc.cli.hygiene import gitproc\n", "cli/hygiene/__init__.py": "",
          "cli/hygiene/gitproc.py": ""}, "reachable"),
    ],
)  # fmt: skip
def test_planted_violations_are_reported(tmp_path: Path, files: dict[str, str], needle: str) -> None:
    found = violations(tree(tmp_path, files))
    assert found and all(FORMAT.match(v) for v in found), found
    assert any(needle in v for v in found), found


def test_a_starter_outside_the_closure_is_not_reported(tmp_path: Path) -> None:
    assert violations(tree(tmp_path, {"cli/other.py": "import os\nos.system('x')\n"})) == []
