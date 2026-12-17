"""F087: a test that runs the CLI's process-wide `setup_logging()` leaves no trace for the next test, so a
scrub filter can't hide a leak from later log checks (tests/conftest.py restores handlers, filters,
levels, hooks and captured warnings). The two tests run in file order."""

import logging
import sys

from hc import cli
from hc.core import redact


def _handlers() -> list[logging.Handler]:
    named = list(logging.Logger.manager.loggerDict.items())
    loggers = [logging.getLogger(), logging.getLogger("hc")]
    loggers += [lg for name, lg in named if name.startswith("hc.") and isinstance(lg, logging.Logger)]
    return [handler for logger in loggers for handler in logger.handlers]


def test_1_main_installs_filters_on_handlers_it_did_not_create() -> None:
    assert cli.main(["--version"]) == 0
    assert any(isinstance(f, redact.ScrubHandlerFilter) for h in _handlers() for f in h.filters)


def test_2_the_next_test_sees_no_scrub_filter_and_no_cli_state() -> None:
    for handler in _handlers():
        assert not any(isinstance(f, redact.ScrubHandlerFilter) for f in handler.filters), handler
        assert not getattr(handler, "hc_cli", False)
    assert not getattr(sys.excepthook, "hc_scrub", False)
    assert not getattr(sys.unraisablehook, "hc_scrub", False)
    assert getattr(logging, "_warnings_showwarning", None) is None
