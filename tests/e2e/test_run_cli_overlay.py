"""F069 e2e (contract § 6 step 2; evaluator FAIL item 6): `hc run --live` end to end with the real
BrainServer, a fake spawner, an in-process fake client and the card on a real pseudo-terminal (as
test_run_cli_bring_forward).

With `overlay` in the client's hello, every `act` on the wire is immediately preceded by an `overlay` from the
same agent that points at the target (cursor not null); the turn's first and last overlays hide the cursor.
Without `overlay` in the hello, no overlay goes out and the acts are the same. Offline; nothing is posted.
"""

from pathlib import Path

import pytest

from e2e import test_run_cli_bring_forward as bf
from e2e.test_run_cli_bring_forward import Client, client_bin, live  # noqa: F401 (client_bin is a fixture)
from hc.providers.fake import Text

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def tap_script(monkeypatch: pytest.MonkeyPatch) -> None:
    """A tap (Live typing outside the practice app is refused until undo is ready, F062)."""
    monkeypatch.setattr(bf, "PUT", [Text("tap e1\n")])


async def test_every_act_is_preceded_by_its_cursor(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:  # noqa: F811
    run = await live(
        short_tmp, tmp_path, client_bin, client=Client(caps=("stop_tap", "overlay"), off_stage=0)
    )
    assert run.code == 0, run.err
    seen = run.client.seen
    acts = [i for i, m in enumerate(seen) if m["type"] == "act"]
    assert acts, "the turn wrote no act"
    for i in acts:
        before = seen[i - 1]
        assert before["type"] == "overlay" and before["agent"] == seen[i]["agent"]
        assert before["body"]["cursor"] is not None
    overlays = [m for m in seen if m["type"] == "overlay"]
    assert overlays[0]["body"]["cursor"] is None and overlays[-1]["body"]["cursor"] is None


async def test_no_overlay_without_the_capability(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:  # noqa: F811
    on = await live(short_tmp, tmp_path, client_bin, client=Client(caps=("stop_tap", "overlay"), off_stage=0))
    off = await live(short_tmp, tmp_path, client_bin, client=Client(caps=("stop_tap",), off_stage=0))
    assert off.code == on.code == 0, off.err
    assert "overlay" not in off.client.types()
    assert [t for t in on.client.types() if t != "overlay"] == off.client.types()
