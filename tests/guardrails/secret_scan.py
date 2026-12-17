"""The plan section 9 "no secrets" guardrail (F087): nothing a test makes the brain output holds a key.

`tests/unit/providers/conftest.py` wires this over the whole provider suite:
- `capture()` attaches a capturing handler to the `hc` logger for each test. The handler carries the
  production scrub filter (`redact.install`), so it sees exactly what a real log handler would write;
- `record_capsys()` adds whatever the test reads back from capsys to the same list, and `record_raises()`
  keeps every `ExceptionInfo` that `pytest.raises` hands the test;
- the `pytest_runtest_makereport` hook calls `check()`, which scans the captured log text and capsys
  reads, the report's captured-output sections, and `str` and `repr` of every `ProviderError` in the
  test's raised exception or caught by `pytest.raises` (and their chains), and fails the report on any
  hit. Only outputs are scanned, never the test's own inputs.

`scan()` looks for the fake-key fixtures' exact values, the current values of `HC_*` env variables
(8 characters or more) and vendor key shapes. Hits are reported by kind only, never by value.
"""

import logging
import os
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from hc.core import redact
from hc.providers.base import ProviderError

_SHAPES = {
    "sk- key": re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9]"),
    "AIza key": re.compile(r"\bAIza[0-9A-Za-z_\-]"),
    "xai- key": re.compile(r"\bxai-[A-Za-z0-9]"),
    "gsk_ key": re.compile(r"\bgsk_[A-Za-z0-9]"),
    "bearer token": re.compile(r"(?i)\bbearer\s+(?!\[redacted\])[A-Za-z0-9]"),
    "key header": re.compile(r"(?i)\bx-(?:goog-)?api-key[\"']?\s*:\s*[\"']?(?!\[redacted\])[A-Za-z0-9]"),
    "key= parameter": re.compile(r"(?i)[?&](?:api_)?key=(?!\[redacted\])[A-Za-z0-9]"),
    "gh?_ token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]"),
    "xox token": re.compile(r"\bxox[a-z]-[A-Za-z0-9]"),
    "URL credentials": re.compile(r"(?i)\b[a-z][a-z0-9+.\-]{0,30}://[^\s/@:]+:[^\s@]+@"),
}
_ENV_NAME = re.compile(r"HC_[A-Z0-9_]+")
MIN_ENV_VALUE = 8
LOGS = pytest.StashKey[list[str]]()
RAISED = pytest.StashKey[list[Any]]()


def env_values() -> list[str]:
    values = (value.strip(" \t") for name, value in os.environ.items() if _ENV_NAME.fullmatch(name))
    return [value for value in values if len(value) >= MIN_ENV_VALUE]


def scan(texts: Iterable[str], fakes: Iterable[str] = ()) -> list[str]:
    """One finding per hit, naming its kind and where it was, never the matched text."""
    exact = [*fakes, *env_values()]
    findings = []
    for where, text in enumerate(texts):
        findings += [f"text {where}: exact fake key or HC_* value" for value in exact if value in text]
        findings += [f"text {where}: {kind}" for kind, shape in _SHAPES.items() if shape.search(text)]
    return findings


class _Capture(logging.Handler):
    def __init__(self, lines: list[str]) -> None:
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
        self._lines = lines

    def emit(self, record: logging.LogRecord) -> None:
        self._lines.append(self.format(record))


@contextmanager
def capture() -> Iterator[list[str]]:
    """Every `hc` log line written while open, as the production-filtered handler formats it."""
    lines: list[str] = []
    handler = redact.install(_Capture(lines))
    logger = logging.getLogger("hc")
    level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        yield lines
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


def surfaced(exc: BaseException | None) -> list[str]:
    """`str` and `repr` of every ProviderError on the exception and its cause/context chain."""
    texts: list[str] = []
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, ProviderError):
            texts += [str(exc), repr(exc)]
        exc = exc.__cause__ or exc.__context__
    return texts


class _Recording:
    """Wraps the context manager `pytest.raises` returns, keeping the ExceptionInfo it hands out."""

    def __init__(self, inner: Any, raised: list[Any]) -> None:
        self._inner, self._raised = inner, raised

    def __enter__(self) -> Any:
        info = self._inner.__enter__()
        self._raised.append(info)
        return info

    def __exit__(self, *exc: Any) -> Any:
        return self._inner.__exit__(*exc)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def record_raises(monkeypatch: pytest.MonkeyPatch, raised: list[Any]) -> None:
    real = pytest.raises

    def raises(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        if isinstance(result, pytest.ExceptionInfo):  # the call form: already filled
            raised.append(result)
            return result
        return _Recording(result, raised)

    monkeypatch.setattr(pytest, "raises", raises)


def record_capsys(monkeypatch: pytest.MonkeyPatch, outputs: list[str]) -> None:
    real = pytest.CaptureFixture.readouterr

    def readouterr(self: pytest.CaptureFixture[Any]) -> Any:
        result = real(self)
        outputs.extend(str(part) for part in result)
        return result

    monkeypatch.setattr(pytest.CaptureFixture, "readouterr", readouterr)


def raised_texts(raised: Iterable[Any]) -> list[str]:
    """`surfaced()` of every filled ExceptionInfo (one whose block raised nothing is skipped)."""
    texts: list[str] = []
    for info in raised:
        try:
            value = info.value
        except AssertionError, AttributeError:
            continue
        texts += surfaced(value)
    return texts


def check(item: pytest.Item, call: pytest.CallInfo[Any], report: pytest.TestReport,
          fakes: Iterable[str]) -> None:  # fmt: skip
    """Fail the call-phase report when the test's log output or raised ProviderError holds a secret."""
    if call.when != "call":
        return
    raised = call.excinfo.value if call.excinfo is not None else None
    sections = [content for _, content in getattr(report, "sections", [])]
    texts = [
        *item.stash.get(LOGS, []),
        *sections,
        *surfaced(raised),
        *raised_texts(item.stash.get(RAISED, [])),
    ]
    findings = scan(texts, fakes)
    if findings:
        report.outcome = "failed"
        report.longrepr = "secret-scan guardrail (F087): " + "; ".join(findings)
