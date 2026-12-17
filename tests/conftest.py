"""Undo the CLI's process-wide setup (`hc.cli.setup_logging`, F087) after every test, so a scrub filter
left behind can't pre-scrub later records and hide a leak from another test's log checks.

Before each test, every handler on root, `hc` and the `hc.*` loggers is snapshotted with its filters and
level; after the test each of those handlers gets them back exactly, the CLI's own handler is removed,
and the excepthooks (the unraisable hook too, F030) and captured warnings are restored. Handler lists
themselves are not reset: pytest adds and removes its own per-phase root handlers, and those are
discarded with their phase."""

import logging
import sys
import threading
from collections.abc import Iterator

import pytest


def _loggers() -> list[logging.Logger]:
    named = list(logging.Logger.manager.loggerDict.items())
    children = [lg for name, lg in named if name.startswith("hc.") and isinstance(lg, logging.Logger)]
    return [logging.getLogger(), logging.getLogger("hc"), *children]


def _captured() -> bool:
    return getattr(logging, "_warnings_showwarning", None) is not None


@pytest.fixture(autouse=True)
def restore_cli_process_state() -> Iterator[None]:
    handlers = {id(h): h for logger in _loggers() for h in logger.handlers}
    saved = {key: (list(h.filters), h.level) for key, h in handlers.items()}
    hooks = (sys.excepthook, threading.excepthook, sys.unraisablehook)
    captured = _captured()
    yield
    for logger in _loggers():
        for handler in [h for h in logger.handlers if getattr(h, "hc_cli", False)]:
            logger.removeHandler(handler)
    for key, (filters, level) in saved.items():
        handlers[key].filters[:] = filters
        handlers[key].setLevel(level)
    if getattr(sys.excepthook, "hc_scrub", False):
        sys.excepthook = hooks[0]
    if getattr(threading.excepthook, "hc_scrub", False):
        threading.excepthook = hooks[1]
    if getattr(sys.unraisablehook, "hc_scrub", False):
        sys.unraisablehook = hooks[2]
    if _captured() and not captured:
        logging.captureWarnings(False)
