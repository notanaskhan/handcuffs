"""The secret-scan guardrail (tests/guardrails/secret_scan.py, F087) over the whole provider suite."""

from collections.abc import Generator, Iterator
from typing import Any

import pytest

from guardrails import secret_scan
from unit.providers.adapter_helpers import ANTHROPIC_KEY, GEMINI_KEY
from unit.providers.check_helpers import DUMMY_KEY
from unit.providers.compat_helpers import FAKE_KEY

FAKE_KEYS = (FAKE_KEY, ANTHROPIC_KEY, GEMINI_KEY, DUMMY_KEY)


@pytest.fixture(autouse=True)
def secret_scan_outputs(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """`hc` log lines, what the test read from capsys, and every pytest.raises ExceptionInfo."""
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
