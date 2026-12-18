"""F154 setup tests (docs/sprints/F154.md § 6.5, item 10): every test here runs with HOME and TMPDIR set to
per-test temp folders, never the real home, and passes explicit paths to the routing loader. The F087
secret-scan guardrail (tests/guardrails/secret_scan.py) is wired over these tests with a canary key in
`HC_ANTHROPIC_KEY`, so any output holding it fails the test."""

import secrets
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any

import pytest

from guardrails import secret_scan

CANARY = "hcF154canary" + secrets.token_hex(12)
FAKE_KEYS = (CANARY,)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TMPDIR", str(tmp_path_factory.mktemp("tmp")))
    monkeypatch.setenv("HC_ANTHROPIC_KEY", CANARY)
    return home


@pytest.fixture(autouse=True)
def secret_scan_outputs(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    with secret_scan.capture() as lines:
        request.node.stash[secret_scan.LOGS] = lines
        request.node.stash[secret_scan.RAISED] = raised = []
        secret_scan.record_capsys(monkeypatch, lines)
        secret_scan.record_raises(monkeypatch, raised)
        yield


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Generator[None, Any, Any]:
    report = yield
    secret_scan.check(item, call, report, FAKE_KEYS)
    return report
