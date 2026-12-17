"""F107 test steps 2 and 3 with `hc session` in a real subprocess (docs/sprints/F107.md, Rev 2 R8/R9):
the brain gets its key from the environment only, as the menu-bar app gives it. The planner is the real
Anthropic adapter over a mock transport (offline; tests/e2e/app_session_keyed.py). After a task, nothing
the tree leaves behind holds the key: the app-channel lines, the brain's stderr, the timing log, the run
dir and every other file under the per-test HOME and TMPDIR. The client's env never holds a provider key.
A planted leak is caught (negative control)."""

import json
import os
import secrets
import select
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from guardrails import secret_scan
from hc.cli.spawn import client_env
from hc.core import redact

ROOT = Path(__file__).parents[2]
PROVIDERS = redact.KEY_PROVIDERS + redact.STT_KEY_PROVIDERS


def canary(prefix: str = "hcF107canary") -> str:
    """Fresh per run; by default not a provider key shape, so a hit is the exact value (R8)."""
    return prefix + secrets.token_hex(12)


class KeyedTree:
    """The wrapper subprocess with the app's two descriptors and a provider key in its environment."""

    def __init__(self, mode: str, root: Path, keys: dict[str, str]) -> None:
        self.home, self.tmp = root / "home", root / "tmp"
        self.home.mkdir()
        self.tmp.mkdir()
        self.run_dir = self.home / "run"
        self.report = self.home / "report.json"
        self.app, brain = socket.socketpair()
        stop_read, self.stop_write = os.pipe()
        env = {
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "PATH": "/usr/bin:/bin",
            "HC_APP_FD": str(brain.fileno()),
            "HC_APP_STOP_FD": str(stop_read),
            "PYTHONPATH": f"{ROOT / 'brain'}:{ROOT / 'tests'}",
            **keys,
        }
        self.stderr = (root / "wrapper-stderr.txt").open("wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "e2e.app_session_wrapper", mode, str(self.run_dir), str(self.report)],
            env=env, cwd=ROOT, pass_fds=(brain.fileno(), stop_read),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self.stderr,
        )  # fmt: skip
        brain.close()
        os.close(stop_read)
        self.buffer = b""
        self.lines: list[str] = []

    def recv(self, timeout: float = 30.0) -> dict[str, Any]:
        while b"\n" not in self.buffer:
            ready, _, _ = select.select([self.app], [], [], timeout)
            assert ready, "no app-channel message"
            data = self.app.recv(65536)
            assert data, "the tree closed the channel"
            self.buffer += data
        line, self.buffer = self.buffer.split(b"\n", 1)
        self.lines.append(line.decode())
        return json.loads(line)  # type: ignore[no-any-return]

    def until(self, kind: str) -> dict[str, Any]:
        while (message := self.recv())["type"] != kind:
            pass
        return message

    def send(self, kind: str, **body: Any) -> None:
        self.app.sendall((json.dumps({"v": 1, "type": kind, "body": body}) + "\n").encode())

    def run_one_task(self) -> dict[str, Any]:
        self.until("state")
        self.send("task", id="tsk_0000000000000001", text="press it", app="com.apple.Notes")
        self.until("result")
        self.send("bye")
        self.until("ended")
        assert self.proc.wait(timeout=30) == 0
        self.stderr.close()
        return json.loads(self.report.read_text())  # type: ignore[no-any-return]

    def close(self) -> None:
        self.app.close()
        os.close(self.stop_write)
        if not self.stderr.closed:
            self.stderr.close()
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)


def everything_under(root: Path) -> list[str]:
    """Every file the run left (run dir, traces, reports, timing log, stderr dumps), as text."""
    texts = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            texts.append(path.read_bytes().decode("utf-8", errors="replace"))
    return texts


def run_keyed(mode: str, root: Path, key: str) -> tuple[KeyedTree, dict[str, Any], list[str]]:
    others = {f"HC_{p.upper()}_KEY": canary() for p in PROVIDERS if p != "anthropic"}
    tree = KeyedTree(mode, root, {"HC_ANTHROPIC_KEY": key, **others})
    try:
        report = tree.run_one_task()
    finally:
        tree.close()
    return tree, report, [key, *others.values()]


@pytest.mark.timing
@pytest.mark.parametrize("mode", ["keyed-401", "keyed-200"])
def test_the_key_reaches_the_provider_and_nothing_left_behind_holds_it(short_tmp: Path, mode: str) -> None:
    key = canary()
    tree, report, all_keys = run_keyed(mode, short_tmp, key)
    assert report["requests"] >= 1 and report["key_matched"] == report["requests"]  # positive control
    assert tree.report.exists() and (tree.home / "brain-stderr.txt").exists()
    assert any(tree.home.joinpath("Library/Logs/handcuffs").glob("timing-*.jsonl"))
    # the run dir is removed when the tree ends; whatever is left of it is under short_tmp and scanned
    texts = [*tree.lines, *everything_under(short_tmp)]
    assert secret_scan.scan(texts, fakes=all_keys) == []
    assert all(key not in text for text in texts)


@pytest.mark.timing
def test_a_vendor_shaped_key_is_not_left_behind_either(short_tmp: Path) -> None:
    key = canary("sk-ant-api03-f107")
    _, report, all_keys = run_keyed("keyed-401", short_tmp, key)
    assert report["key_matched"] >= 1
    assert secret_scan.scan(everything_under(short_tmp), fakes=all_keys) == []


@pytest.mark.timing
def test_the_client_env_holds_no_provider_key(short_tmp: Path) -> None:  # R9
    _, report, _ = run_keyed("keyed-401", short_tmp, canary())
    names = report["client_env_names"]
    assert names, "the session spawned its client"
    for env in names:
        assert not [n for n in env if n.endswith("_KEY") or n in ("HC_ANTHROPIC_WORK",)]


@pytest.mark.timing
def test_a_planted_leak_is_caught(short_tmp: Path) -> None:  # the scan's negative control
    key = canary()
    _, _, all_keys = run_keyed("keyed-leak", short_tmp, key)
    found = secret_scan.scan(everything_under(short_tmp), fakes=all_keys)
    assert found and all(key not in line for line in found)  # findings never echo the value


def test_client_env_drops_every_provider_key() -> None:  # R9, offline unit form
    base = {f"HC_{p.upper()}_KEY": canary() for p in PROVIDERS}
    base |= {"HC_ANTHROPIC_WORK": canary(), "HOME": "/Users/x", "LANG": "en_US.UTF-8", "PATH": "/evil"}
    env = client_env(5, Path("/tmp/s"), base, app_stop_fd=6)
    assert not any(value in env.values() for name, value in base.items() if name.startswith("HC_"))
    assert set(env) == {"HOME", "LANG", "HC_SESSION_TOKEN_FD", "HC_SOCKET", "HC_APP_STOP_FD"}
