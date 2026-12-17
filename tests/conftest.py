"""Undo the CLI's process-wide setup (`hc.cli.setup_logging`, F087) after every test that ran it: its
stderr handler on root, its excepthooks and captured warnings. Nothing else is touched (pytest adds and
removes its own root handlers around each phase)."""

import logging
import sys
import threading
from collections.abc import Iterator

import pytest


def _captured() -> bool:
    return getattr(logging, "_warnings_showwarning", None) is not None


@pytest.fixture(autouse=True)
def restore_cli_process_state() -> Iterator[None]:
    hooks = (sys.excepthook, threading.excepthook)
    captured = _captured()
    yield
    for logger in (logging.getLogger(), logging.getLogger("hc")):
        for handler in [h for h in logger.handlers if getattr(h, "hc_cli", False)]:
            logger.removeHandler(handler)
    if getattr(sys.excepthook, "hc_scrub", False):
        sys.excepthook = hooks[0]
    if getattr(threading.excepthook, "hc_scrub", False):
        threading.excepthook = hooks[1]
    if _captured() and not captured:
        logging.captureWarnings(False)
