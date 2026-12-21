"""F120 G-L1 / G-L2 over brain/hc, with planted meta tests (each clause catches what it should)."""

from pathlib import Path

import pytest

from guardrails.app_live import file_violations, violations

HC = Path(__file__).parents[2] / "brain/hc"


def test_brain_has_no_live_path_violations() -> None:
    assert violations(HC) == []


def test_the_app_live_module_exists_and_session_cmd_uses_it() -> None:
    assert (HC / "cli/app_live.py").is_file()
    assert "hc.cli.app_live" in (HC / "cli/session_cmd.py").read_text()


@pytest.mark.parametrize(
    ("rel", "source", "clause"),
    [
        ("cli/app_tasks.py", 'X = "HC_APP_LIVE"\n', "G-L1a"),
        ("cli/app_turn.py", "from hc.cli.app_live import TreeLive\n", "G-L1c"),
        ("cli/run_cmd.py", "import hc.cli.app_live\n", "G-L2"),
        ("cli/app_live.py", "from hc.cli.live_phrase import tty_reader\n", "G-L2"),
        ("cli/session_cmd.py", "def run():\n    take_live({})\n", "G-L1b"),
        ("cli/session_cmd.py", "def run():\n    SessionConfig(live_capable=True)\n", "G-L1b"),
        ("cli/app_tasks.py", "def f(tree):\n    tree.live = lambda: True\n", "G-L1e"),
        ("cli/app_turn.py", "def f(t):\n    t.act_sender = None\n", "G-L1e"),
        ("cli/app_turn.py", "def f(t, n):\n    setattr(t, n, 1)\n", "G-L1e"),
        ("cli/app_turn.py", "class Other:\n    def live(self):\n        return True\n", "G-L1e"),
        ("cli/session_cmd.py",
         "class Tree:\n    def on_message(self, m):\n        self._live.arm()\n", "G-L1d"),
    ],
)  # fmt: skip
def test_planted_violations_are_caught(rel: str, source: str, clause: str) -> None:
    assert any(clause in v for v in file_violations(rel, source)), file_violations(rel, source)


def test_the_allowed_shapes_pass() -> None:
    ok = (
        "import os\n"
        "def take_live(environ):\n    return environ.pop('HC_APP_LIVE', None) == '1'\n"
        "def session_main(args):\n    live = take_live(os.environ)\n    SessionConfig(live_capable=live)\n"
        "class Tree:\n    def live(self):\n        return False\n"
        "    def act_sender(self, link):\n        return None\n"
        "    def on_message(self, m):\n        return None\n"
    )
    assert file_violations("cli/session_cmd.py", ok) == []
