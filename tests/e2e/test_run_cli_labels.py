"""F188 test step 5 (contract D6, Rev 1 item 4): `hc run` prints the labels line right after its header,
built from the labels the session's gate uses. Offline; nothing is posted."""

from pathlib import Path

import pytest

from e2e.test_run_cli import THREE, WHO, client_bin, run  # noqa: F401
from hc.providers.fake import FakeProvider
from hc.session import run_text as text
from hc.session import session as session_module


@pytest.mark.asyncio
async def test_the_labels_line_follows_the_header(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE))
    lines = result.out.splitlines()
    assert lines[0] == text.header("cli", "Notes")
    assert lines[1] == f"Sends: on (asks once) · Spends: on (asks once) · {WHO}"


@pytest.mark.asyncio
async def test_spends_off_in_the_gate_shows_off(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    monkeypatch.setattr(
        session_module, "CLI_RUN_PROFILE", replace(session_module.CLI_RUN_PROFILE, spends=False)
    )
    result = await run(short_tmp, tmp_path, client_bin, FakeProvider(THREE), monkeypatch=monkeypatch)
    lines = result.out.splitlines()
    assert lines[1] == f"Sends: on (asks once) · Spends: off · {WHO}"
    (session,) = result.sessions
    assert session.ctx.labels.spends is False  # the line and the gate read the same labels
