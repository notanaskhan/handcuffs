"""F087 guardrail: after `cli.setup_logging()` every handler on root, `hc` and its child loggers carries the
scrub filter, so no record reaches a handler unscrubbed, even with `hc` at DEBUG and a root handler that
was there first. `tests/conftest.py` undoes the CLI's process-wide setup after each test."""

import logging
from collections.abc import Iterator

import pytest

from hc import cli
from hc.core import redact

FAKE = "sk-ant-FAKE-notreal-0012"


class Plain(logging.Handler):
    def __init__(self, level: int = logging.NOTSET) -> None:
        super().__init__(level)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage() + (record.exc_text or ""))


def hc_loggers() -> list[logging.Logger]:
    named = logging.Logger.manager.loggerDict.items()
    children = [lg for name, lg in named if name.startswith("hc.") and isinstance(lg, logging.Logger)]
    return [logging.getLogger("hc"), *children]


@pytest.fixture
def plain() -> Iterator[tuple[Plain, Plain]]:
    root, child = Plain(), Plain(logging.ERROR)
    hc, server = logging.getLogger("hc"), logging.getLogger("hc.server")
    old = hc.level
    logging.getLogger().addHandler(root)
    server.addHandler(child)
    hc.setLevel(logging.DEBUG)
    try:
        yield root, child
    finally:
        logging.getLogger().removeHandler(root)
        server.removeHandler(child)
        hc.setLevel(old)


def test_every_handler_carries_the_filter(plain: tuple[Plain, Plain]) -> None:
    cli.setup_logging()
    for logger in [logging.getLogger(), *hc_loggers()]:
        for handler in logger.handlers:
            assert any(isinstance(f, redact.ScrubHandlerFilter) for f in handler.filters), (logger, handler)


def test_hc_at_debug_with_a_root_handler_first(plain: tuple[Plain, Plain]) -> None:
    root, child = plain
    cli.setup_logging()
    logging.getLogger("hc.server").debug("debug %s", FAKE)  # below the child handler's ERROR level
    assert root.messages == ["debug [redacted]"] and child.messages == []
    assert child.level == logging.NOTSET  # its level now lives in the filter, after scrubbing
