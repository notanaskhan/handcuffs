"""F101 G-B1/G-B3/G-B4/G-B5/G-B6 on the real tree, each with a planted meta test
(guardrails/app_session.py)."""

import re
from pathlib import Path

import pytest

from guardrails.app_session import violations

HC = Path(__file__).parents[2] / "brain/hc"
FORMAT = re.compile(r"^brain/hc/\S+\.py:\d+: G-B\d .+ Fix: .+")


def test_real_tree_is_clean() -> None:
    assert violations(HC) == []


def plant(tmp_path: Path, rel: str, source: str) -> list[str]:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source)
    found = violations(tmp_path)
    assert found and all(FORMAT.match(v) for v in found), found
    return found


@pytest.mark.parametrize(
    ("rel", "source", "rule"),
    [
        ("session/x.py", 'import os\nfd = os.environ["HC_APP_STOP_FD"]\n', "G-B1"),
        ("cli/run_cmd.py", 'ENV = "HC_APP_FD"\n', "G-B1"),
        ("cli/session_cmd.py", "import os\ndef f(stop_fd):\n    return os.read(stop_fd, 1)\n", "G-B1"),
        ("cli/spawn.py", "import subprocess\nsubprocess.Popen(['x'], start_new_session=True)\n", "G-B3"),
        ("cli/spawn.py", "import subprocess\nsubprocess.Popen(['x'], start_new_session=detach)\n", "G-B3"),
        ("cli/spawn.py", "import subprocess\nsubprocess.Popen(['x'], process_group=0)\n", "G-B3"),
        ("cli/spawn.py", "import subprocess\nsubprocess.Popen(['x'], preexec_fn=print)\n", "G-B3"),
        ("core/x.py", 'import os\nos.environ.get("HC_TEST_HANG_LOOP")\n', "G-B4"),
        ("cli/session_cmd.py", "from hc.session.confirm_terminal import TerminalPrompter\n", "G-B5"),
        ("cli/session_cmd.py", "from hc.session import confirm_terminal\n", "G-B5"),
        ("cli/task_body.py", "from hc.cli.live_phrase import tty_reader\n", "G-B5"),
        ("cli/session_cmd.py", "from hc.session.live_arm import arm_live\n", "G-B6"),
        ("cli/task_body.py", "from hc.session.live import LiveState\n", "G-B6"),
        ("cli/session_cmd.py", "def f(switch):\n    switch.add_stop_hook(print)\n", "G-B6"),
        ("cli/session_cmd.py", "from hc.safety.gate import Mode\nx = Mode.LIVE\n", "G-B6"),
        ("cli/task_body.py", "async def run_one(session, task, *, live=False):\n    pass\n", "G-B6"),
        ("cli/task_body.py", "async def run_one(session, task, armed: LiveState):\n    pass\n", "G-B6"),
    ],
)  # fmt: skip
def test_planted_violations_fail(tmp_path: Path, rel: str, source: str, rule: str) -> None:
    assert any(f": {rule} " in v for v in plant(tmp_path, rel, source))


def test_allowed_forms_pass(tmp_path: Path) -> None:
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli/session_cmd.py").write_text('import os\nX = "HC_APP_FD"\nos.read(app_fd, 1)\n')
    (tmp_path / "cli/spawn.py").write_text(
        'import subprocess\nY = "HC_APP_STOP_FD"\nsubprocess.Popen(["x"], close_fds=True)\n'
        'subprocess.Popen(["x"], start_new_session=new_session(env))\n'  # ADR 0046: off only in an app tree
    )
    (tmp_path / "cli/run_cmd.py").write_text("from hc.session.live_arm import arm_live\n")  # F036's home
    assert violations(tmp_path) == []
