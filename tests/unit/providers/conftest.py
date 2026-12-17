"""The secret-scan guardrail (tests/guardrails/secret_scan.py, F087) over the whole provider suite."""

from collections.abc import Generator, Iterator
from typing import Any

import pytest

from guardrails import secret_scan
from unit.providers.adapter_helpers import ANTHROPIC_KEY, GEMINI_KEY
from unit.providers.compat_helpers import FAKE_KEY

FAKE_KEYS = (FAKE_KEY, ANTHROPIC_KEY, GEMINI_KEY)


@pytest.fixture(autouse=True)
def secret_scan_logs(request: pytest.FixtureRequest) -> Iterator[None]:
    with secret_scan.capture() as lines:
        request.node.stash[secret_scan.LOGS] = lines
        yield


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Generator[None, Any, Any]:
    report = yield
    secret_scan.check(item, call, report, FAKE_KEYS)
    return report
