"""F087 log redaction: `redact.ScrubHandlerFilter` on handlers (not loggers), installed by
`redact.install(handler)`, which the CLI calls. Fake keys only."""

import logging
from collections.abc import Iterator
from typing import Any

import pytest

from hc.core import redact

FAKE = "sk-ant-FAKE-notreal-0002"


class Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
        self.lines: list[str] = []
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)
        self.lines.append(self.format(record))

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@pytest.fixture
def cap() -> Iterator[Capture]:
    handler = redact.install(Capture())
    logger = logging.getLogger("hc")
    old = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old)


def test_install_returns_the_handler_with_one_filter() -> None:
    handler = Capture()
    assert redact.install(handler) is handler
    redact.install(handler)
    assert sum(isinstance(f, redact.ScrubHandlerFilter) for f in handler.filters) == 1


def test_a_child_logger_record_is_scrubbed(cap: Capture) -> None:
    logging.getLogger("hc.server").warning("auth failed with %s", FAKE)
    assert FAKE not in cap.text and "FAKE" not in cap.text
    assert "hc.server WARNING auth failed with [redacted]" in cap.text
    assert cap.records[0].args == ()


def test_a_key_split_between_msg_and_args(cap: Capture) -> None:
    logging.getLogger("hc.server").error("x-api-key: sk-ant-%s%s", "FAKE-", "notreal-0002")
    assert "notreal" not in cap.text and "FAKE" not in cap.text


def test_percent_d_args_still_format(cap: Capture) -> None:
    logging.getLogger("hc.providers").info("status %d after %.1f s for %s", 401, 1.5, FAKE)
    assert cap.records[0].getMessage() == "status 401 after 1.5 s for [redacted]"


def test_an_exception_carrying_a_key(cap: Capture) -> None:
    try:
        raise RuntimeError(f"upstream said Bearer {FAKE}")
    except RuntimeError:
        logging.getLogger("hc.server").exception("request failed")
    record = cap.records[0]
    assert record.exc_info is None and record.exc_text is not None
    assert "Traceback" in cap.text and "RuntimeError" in cap.text
    assert "notreal" not in cap.text  # the value; the source line naming `FAKE` may show


def test_stack_info_is_scrubbed(cap: Capture) -> None:
    def deep(token: str) -> None:
        logging.getLogger("hc.server").warning("where %s", token, stack_info=True)

    deep(FAKE)
    assert cap.records[0].stack_info is None and "Stack (most recent call last)" in cap.text
    assert "notreal" not in cap.text


def test_a_key_at_ten_thousand_characters(cap: Capture) -> None:
    logging.getLogger("hc.server").warning("%s%s tail", "w " * 5000, FAKE)
    message = cap.records[0].getMessage()
    assert "FAKE" not in message and message.endswith("[redacted] tail") and len(message) > 10_000


def test_an_oversized_record_is_dropped(cap: Capture) -> None:
    logging.getLogger("hc.server").warning("big %s %s", FAKE, "z " * (redact.LOG_CAP // 2 + 1))
    assert cap.records[0].getMessage() == "[log record too large]"


def test_an_unformattable_record_keeps_no_args(cap: Capture) -> None:
    logging.getLogger("hc.server").warning("two %s %s", FAKE)  # one arg short
    assert "FAKE" not in cap.text and cap.records[0].args == ()


def test_the_env_key_value_is_masked_in_logs(cap: Capture, monkeypatch: Any) -> None:
    monkeypatch.setenv("HC_LOGTEST_KEY", "plainFAKEvalue45")
    logging.getLogger("hc").warning("using plainFAKEvalue45")
    assert cap.text.endswith("using [redacted]")


def test_install_moves_the_handler_level_into_the_filter() -> None:
    """A record below a handler's level is still scrubbed, so it can't reach a later handler raw."""
    handler = redact.install(Capture())
    handler.setLevel(logging.WARNING)
    redact.install(handler)
    assert handler.level == logging.NOTSET
    scrubber = next(f for f in handler.filters if isinstance(f, redact.ScrubHandlerFilter))
    assert scrubber.level == logging.WARNING
    record = logging.makeLogRecord({"name": "hc.server", "levelno": logging.DEBUG, "msg": f"k {FAKE}"})
    assert handler.handle(record) is False and handler.records == []
    assert "FAKE" not in record.getMessage()
