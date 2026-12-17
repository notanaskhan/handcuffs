"""F087: what the CLI prints, logs or dumps on a crash is scrubbed (stderr handler on root, excepthooks,
captured warnings, asyncio records). `tests/conftest.py` undoes the process-wide setup after each test."""

import logging
import sys
import threading
import warnings
from typing import Any

from hc import cli
from hc.core import redact

FAKE = "sk-ant-FAKE-notreal-0011"


def ours(handlers: list[logging.Handler]) -> list[logging.Handler]:
    return [h for h in handlers if getattr(h, "hc_cli", False)]


def test_cli_installs_one_scrubbed_root_handler_and_scrubs_what_it_prints(capsys: Any) -> None:
    assert cli.main(["--version"]) == 0
    handlers = ours(logging.getLogger().handlers)
    assert len(handlers) == 1 and handlers[0].level == logging.NOTSET
    assert any(isinstance(f, redact.ScrubHandlerFilter) for f in handlers[0].filters)
    assert cli.main([f"--key={FAKE}"]) == 2
    err = capsys.readouterr().err
    assert "unknown command" in err and "FAKE" not in err
    cli.main(["--version"])
    assert len(ours(logging.getLogger().handlers)) == 1


def test_stderr_handler_still_filters_by_level(capsys: Any) -> None:
    cli.setup_logging()
    logging.getLogger("hc").info("quiet %s", FAKE)
    logging.getLogger("hc.server").warning("loud %s", FAKE)
    err = capsys.readouterr().err
    assert "quiet" not in err and "loud [redacted]" in err


def boom() -> BaseException:
    try:
        try:
            raise ValueError(f"x-api-key: {FAKE}")
        except ValueError as inner:
            err = RuntimeError(f"upstream said Bearer {FAKE}")
            err.add_note(f"retry with token={FAKE}")
            raise err from inner
    except RuntimeError as caught:
        return caught


def test_sys_excepthook_scrubs_a_chained_crash_with_notes(capsys: Any) -> None:
    cli.setup_logging()
    err = boom()
    sys.excepthook(type(err), err, err.__traceback__)
    out = capsys.readouterr().err
    assert "notreal" not in out
    assert "RuntimeError" in out and "ValueError" in out and "direct cause" in out
    assert "retry with [redacted]" in out


def test_threading_excepthook_scrubs(capsys: Any) -> None:
    cli.setup_logging()
    err = boom()
    thread = threading.Thread(name="worker-1")
    threading.excepthook(threading.ExceptHookArgs((type(err), err, err.__traceback__, thread)))
    out = capsys.readouterr().err
    assert "Exception in thread worker-1" in out and "RuntimeError" in out and "notreal" not in out


def test_captured_warnings_and_asyncio_records_are_scrubbed(capsys: Any) -> None:
    cli.setup_logging()
    warnings.showwarning(f"deprecated: token={FAKE}", UserWarning, "x.py", 1)
    logging.getLogger("asyncio").error("Task exception was never retrieved: Bearer %s", FAKE)
    out = capsys.readouterr().err
    assert "deprecated" in out and "Task exception" in out and "notreal" not in out
