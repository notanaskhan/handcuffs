"""G-S1 on the real tree, with planted meta tests (guardrails/child_session.py, ADR 0046 addendum)."""

import re
from pathlib import Path

import pytest

from guardrails.child_session import violations

HC = Path(__file__).parents[2] / "brain/hc"
FORMAT = re.compile(r"^brain/hc/\S+\.py:\d+: G-S1 .+ Fix: .+")
CLIENT = "import subprocess\ndef s(env):\n    return subprocess.Popen(['c'], start_new_session={})\n"
CLIENT_OK = CLIENT.format("own_session(env)")


def test_real_tree_is_clean() -> None:
    assert violations(HC) == []


SITES = ("cli/spawn.py", "cli/hygiene/gitproc.py", "cli/demo/apps.py")  # every process hc starts today


@pytest.mark.parametrize("rel", SITES)
def test_each_real_spawn_site_without_its_own_session_fails(tmp_path: Path, rel: str) -> None:
    """The scan sees each real call: the real file with its start_new_session keyword removed is caught."""
    source = (HC / rel).read_text()
    stripped = re.sub(r"start_new_session=(True|own_session\(env\)),?\s*", "", source)
    assert stripped != source, f"{rel} lost its start_new_session"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_text(stripped)
    found = violations(tmp_path)
    assert found and all(f"brain/hc/{rel}:" in v and "without start_new_session" in v for v in found), found


@pytest.mark.parametrize(
    ("rel", "source"),
    [
        ("x.py", "import subprocess\nsubprocess.Popen(['x'])\n"),
        ("x.py", "import subprocess\nsubprocess.run(['x'], check=False)\n"),
        ("x.py", "import subprocess\nsubprocess.check_output(['x'], start_new_session=False)\n"),
        ("x.py", "import subprocess\nsubprocess.call(['x'], start_new_session=flag)\n"),
        ("x.py", "import subprocess as sp\nsp.check_call(['x'])\n"),
        ("x.py", "from subprocess import Popen\nPopen(['x'])\n"),
        ("x.py", "from subprocess import Popen as P\nP(['x'])\n"),
        ("x.py", "import subprocess\nkw = {}\nsubprocess.Popen(['x'], start_new_session=True, **kw)\n"),
        ("x.py", "import asyncio\nasync def f():\n    await asyncio.create_subprocess_exec('x')\n"),
        ("x.py", "import asyncio\nasync def f():\n    await asyncio.create_subprocess_shell('x')\n"),
        ("x.py", "async def f(loop):\n    await loop.subprocess_exec(object, 'x', start_new_session=True)\n"),
        ("x.py", "import os\nos.posix_spawn('/x', ['x'], {})\n"),
        ("x.py", "import os\nos.posix_spawnp('x', ['x'], {}, setsid=False)\n"),
        ("x.py", "import os\nos.system('x')\n"),
        ("x.py", "import os\nos.fork()\n"),
        ("x.py", "import os\nos.execv('/x', ['x'])\n"),
        ("x.py", "import pty\npty.spawn('x')\n"),
        ("x.py", "import subprocess\nsubprocess.getoutput('x')\n"),
        ("x.py", "import functools, subprocess\nrun = functools.partial(subprocess.Popen, x=1)\n"),
        ("x.py", "import subprocess\nspawn = subprocess.Popen\n"),
        ("cli/other.py", CLIENT_OK),  # the client exception lives in cli/spawn.py only
        ("cli/spawn.py", "import subprocess\nsubprocess.run(['c'], start_new_session=own_session(env))\n"),
        ("cli/spawn.py", CLIENT.format("own_session(e)")),  # only that exact predicate call
        ("cli/spawn.py", CLIENT.format("not own_session(env)")),
    ],
)  # fmt: skip
def test_planted_violations_fail(tmp_path: Path, rel: str, source: str) -> None:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    found = violations(tmp_path)
    assert found and all(FORMAT.match(v) for v in found), found


def test_allowed_forms_pass(tmp_path: Path) -> None:
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli/spawn.py").write_text(CLIENT_OK)
    (tmp_path / "a.py").write_text(
        "import os, subprocess\nfrom subprocess import Popen\n"
        "subprocess.Popen(['x'], start_new_session=True)\nPopen(['x'], start_new_session=True)\n"
        "subprocess.run(['x'], start_new_session=True, check=False)\n"
        "os.posix_spawn('/x', ['x'], {}, setsid=True)\n"
        "live: list[subprocess.Popen[bytes]] = []\n"
        "def f() -> subprocess.Popen[bytes]:\n    return subprocess.Popen(['x'], start_new_session=True)\n"
        "x = subprocess.DEVNULL\n"
    )
    (tmp_path / "b.py").write_text(
        "import asyncio\nasync def f():\n"
        "    await asyncio.create_subprocess_exec('x', start_new_session=True)\nasyncio.run(f())\n"
    )
    assert violations(tmp_path) == []
