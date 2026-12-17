"""F087 negative and positive controls for the secret-scan guardrail (no deliberately failing test)."""

import logging
from types import SimpleNamespace
from typing import Any

import pytest

from guardrails import secret_scan
from hc.providers.base import ProviderError

FAKE = "sk-ant-FAKE-notreal-0007"
PLANTED = [
    f"hc.server WARNING leaked {FAKE}",
    "hc INFO got AIzaFAKEnotreal0007",
    "hc INFO got xai-FAKEnotreal0007",
    "hc INFO got gsk_FAKEnotreal0007",
    "hc INFO header Authorization: Bearer FAKEtok0007",
    "hc INFO header x-goog-api-key: FAKEnotreal0007",
    "hc INFO url /v1/m?alt=sse&key=FAKEnotreal0007",
]


@pytest.mark.parametrize("text", PLANTED)
def test_planted_output_is_reported(text: str) -> None:
    findings = secret_scan.scan(["clean line", text])
    assert findings and all(f.startswith("text 1: ") for f in findings)
    assert not any("FAKE" in f for f in findings)  # findings never repeat the value


def test_exact_fake_values_and_env_values_are_reported(monkeypatch: Any) -> None:
    assert secret_scan.scan(["echo plainFAKE0007value"], ["plainFAKE0007value"])
    monkeypatch.setenv("HC_SCANTEST_KEY", "plainFAKEvalue47")
    assert secret_scan.scan(["echo plainFAKEvalue47"])
    monkeypatch.setenv("HC_SCANTEST_KEY", "short")
    assert secret_scan.scan(["a short line"]) == []


@pytest.mark.parametrize(
    "text",
    ["hc WARNING auth failed with [redacted]", "HTTP 401 (code 401)", "Bearer [redacted]",
     "x-api-key: [redacted]", "API key missing (set HC_OPENAI_KEY)", "ask for the task-list"],
)  # fmt: skip
def test_clean_output_is_not_reported(text: str) -> None:
    assert secret_scan.scan([text], [FAKE]) == []


def test_capture_sees_what_production_handlers_write() -> None:
    with secret_scan.capture() as lines:
        logging.getLogger("hc.server").warning("leaked %s", FAKE)
    assert lines == ["hc.server WARNING leaked [redacted]"]
    assert secret_scan.scan(lines, [FAKE]) == []


def test_check_fails_a_report_whose_logs_or_raised_error_leak() -> None:
    err = RuntimeError("outer")
    err.__context__ = ProviderError("fine")
    item = SimpleNamespace(stash={secret_scan.LOGS: [f"hc ERROR planted {FAKE}"]})
    call = SimpleNamespace(when="call", excinfo=SimpleNamespace(value=err))
    report = SimpleNamespace(outcome="passed", longrepr=None)
    secret_scan.check(item, call, report, [FAKE])  # type: ignore[arg-type]
    assert report.outcome == "failed" and "secret-scan" in str(report.longrepr)
    assert FAKE not in str(report.longrepr)


def test_check_passes_clean_reports_and_other_phases() -> None:
    item = SimpleNamespace(stash={secret_scan.LOGS: ["hc INFO fine"]})
    for when in ("setup", "call", "teardown"):
        report = SimpleNamespace(outcome="passed", longrepr=None)
        call = SimpleNamespace(when=when, excinfo=None)
        secret_scan.check(item, call, report, [FAKE])  # type: ignore[arg-type]
        assert report.outcome == "passed"


def test_surfaced_follows_the_chain() -> None:
    inner = ProviderError("inner")
    outer = RuntimeError("outer")
    outer.__cause__ = inner
    assert secret_scan.surfaced(outer) == ["inner", "ProviderError('inner')"]
