"""F069 (contract Rev 2.1 § R2.1.5, ADR 0049): a client that left after a quit Apple Event (exit 6) is a stop.

The brain reports it as EXIT_STOPPED (15) with one fixed line, before or after the hello, and never as its own
exit 6 (EXIT_NO_OBSERVATION) or as "no client" (5). Other exit codes keep their old mapping. Fake child only.
"""

import pytest

from e2e.support import exit_with
from e2e.test_observe_cli import cleaned_up, client_bin, observe  # noqa: F401 (client_bin is a fixture)
from hc.session import observe_text as text


def test_the_codes() -> None:
    assert text.CLIENT_QUIT_EVENT == 6
    assert text.EXIT_STOPPED == 15
    assert text.CLIENT_QUIT == "hc: stopped (the client helper was asked to quit)."


@pytest.mark.asyncio
@pytest.mark.parametrize("after", ["start", "hello", "observe"])
async def test_client_exit_6_is_a_stop(short_tmp, tmp_path, client_bin, after: str) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    run = await observe("Notes", short_tmp, tmp_path, exit_with(6, after), client_bin)
    assert run.code == text.EXIT_STOPPED
    assert run.code != text.EXIT_NO_OBSERVATION  # client 6 never surfaces as brain 6
    assert run.err == text.CLIENT_QUIT + "\n"
    assert run.out == ""
    cleaned_up(run)


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [1, 5])
async def test_other_client_exits_keep_their_mapping(short_tmp, tmp_path, client_bin, code: int) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    run = await observe("Notes", short_tmp, tmp_path, exit_with(code, "start"), client_bin)
    assert run.code == text.EXIT_NO_CLIENT
    assert run.err == text.CLIENT_EXITED + "\n"
