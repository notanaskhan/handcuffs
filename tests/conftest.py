"""Undo the CLI's process-wide setup (`hc.cli.setup_logging`, F087) after every test, so a scrub filter
left behind can't pre-scrub later records and hide a leak from another test's log checks.

Before each test, every handler on root, `hc` and the `hc.*` loggers is snapshotted with its filters and
level; after the test each of those handlers gets them back exactly, the CLI's own handler is removed,
and the excepthooks (the unraisable hook too, F030) and captured warnings are restored. Handler lists
themselves are not reset: pytest adds and removes its own per-phase root handlers, and those are
discarded with their phase."""

import asyncio
import gc
import logging
import sys
import threading
from collections.abc import AsyncIterator, Iterator

import pytest
import pytest_asyncio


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


@pytest.fixture(autouse=True)
def asks_switch(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR 0067: a test marked `asks_on` runs with every `[asks]` switch on (the relaxed classes ask)."""
    if request.node.get_closest_marker("asks_on") is not None:
        from unit.safety.asks_support import asks_on

        asks_on(monkeypatch)


@pytest_asyncio.fixture
async def no_lost_tasks(caplog: pytest.LogCaptureFixture) -> AsyncIterator[None]:
    """Opt-in (F034 Rev 2 item 7), async tests only: no task is left pending when the test ends (each one
    would be destroyed pending, or cancelled by the loop's teardown), and asyncio never logged "Task was
    destroyed but it is pending"."""
    caplog.set_level(logging.ERROR, logger="asyncio")
    yield
    for _ in range(5):
        await asyncio.sleep(0)
    current = asyncio.current_task()
    stray = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
    for task in stray:
        task.cancel()
    names = [t.get_name() for t in stray]
    gc.collect()
    lost = [r for r in caplog.records if "Task was destroyed but it is pending" in r.getMessage()]
    assert (names, lost) == ([], []), "a task was left pending"
