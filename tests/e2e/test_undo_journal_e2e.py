"""F062 e2e (docs/sprints/F062.md § 5 I1-I4, I6, I12; Rev 2 R7-R9): `hc run --live` against FixtureApp with
the real BrainServer, a fake spawner and an in-process fake client that answers the insert verified with the
range it wrote. The typed text is the canary. Afterwards:
- no file anywhere under the run's temp dirs holds it in any encoding (I1), and the timing log exists;
- no log record holds it (I2), no crash output (I3), no span or result record (I4);
- `hc run --private` builds the journal latched to the one app (I6, through run_cmd: T13);
- an entry planted in the journal before the run never reaches the planner request (I12, T39).
Offline; nothing is posted."""

import asyncio
import io
import logging
import sys
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, ClassVar

import pytest

from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from e2e.test_run_cli_live import ARM_TYPES, HOSTS
from hc.act.journal import APPLIED, Entry, UndoJournal
from hc.cli import _write_crash, run_cmd
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.base import ProviderRequest
from hc.providers.fake import FakeProvider, Text
from hc.session.run_once import RunSettings
from unit.act.journal_support import CANARY, leaks, make_act, planted, utf16_len

FIXTURE = "dev.hcfixture.FixtureApp"
APP = {"bundle_id": FIXTURE, "name": "FixtureApp", "pid": 4242}
LOCATION = 11


def fixture_client() -> Any:
    """Arms, observes FixtureApp, answers an insert verified with the range it wrote (Rev 2 § 2)."""

    async def run(child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", ARM_TYPES
        conn = await child.connect()
        observes = 0
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            child.requests.append(message)
            if message["type"] == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": "armed",
                                                                "reason": None}})  # fmt: skip
            elif message["type"] == "act":
                args = message["body"]["args"]
                rng = None
                if args["op"] == "insert":
                    rng = {"location": LOCATION, "length": utf16_len(args["text"])}
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": rng, "via": None}})  # fmt: skip
            elif message["type"] == "observe":
                await conn.send(observation_for(message, "observation", gen=41 + observes, app=APP))
                observes += 1
        await forever()
        return None

    return run


class Recording(FakeProvider):
    """Keeps every planner request, to search it for the canary."""

    requests: ClassVar[list[ProviderRequest]] = []

    async def stream(self, request: ProviderRequest) -> AsyncGenerator[Any]:
        Recording.requests.append(request)
        async for chunk in super().stream(request):
            yield chunk


class Journals(UndoJournal):
    """run_cmd's journal, kept for the test to read (the class run_cmd builds is swapped in)."""

    built: ClassVar[list[Journals]] = []
    plant = False

    def clear(self) -> None:
        """Session.aclose drops the journal at the run's end; keep what it held for the test (T16 too)."""
        self.held = {agent: self.entries(agent) for agent in list(self._by_agent)}
        super().clear()

    def __init__(self, private_app: str | None = None, **kw: Any) -> None:
        super().__init__(private_app=private_app, **kw)
        self.held: dict[str, tuple[Entry, ...]] = {}
        Journals.built.append(self)
        if Journals.plant:  # I12: an entry whose text no model ever produced
            self.record(make_act(text=CANARY, agent="agt_zz", action_id="act_planted", bundle=FIXTURE), 1)


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


@pytest.fixture(autouse=True)
def journals(monkeypatch: pytest.MonkeyPatch) -> None:
    Journals.built, Journals.plant, Recording.requests = [], False, []
    monkeypatch.setattr(run_cmd, "UndoJournal", Journals)


async def live_run(short_tmp: Path, tmp_path: Path, client_bin: Path, text: str, *,
                   private: bool = False) -> tuple[int, str, str, FakeSpawner]:  # fmt: skip
    spawner = FakeSpawner(fixture_client())
    script = [Text(f'put e7 "{text}" at end\n'), Text('say "Added it."\n')]
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin, spawn=spawner,
                    clock=FakeClock(), base_env={"HOME": str(tmp_path / "home")}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False,
                                         provider=Recording(script), model="fake-model", reply_grace_s=1.0),
                    read_phrase=lambda _prompt: "accepted")  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Add it", FIXTURE, True, private), cfg), 20)
    return code, cfg.stdout.getvalue(), cfg.stderr.getvalue(), spawner  # type: ignore[attr-defined]


def files_under(*roots: Path) -> list[Path]:
    return [p for root in roots if root.exists() for p in root.rglob("*") if p.is_file()]


@pytest.mark.asyncio
async def test_the_journal_never_reaches_disk_or_logs(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                      caplog: pytest.LogCaptureFixture) -> None:  # fmt: skip
    """T8 (I1, step 3) and T9 (I2), with positive controls."""
    caplog.set_level(logging.DEBUG)
    code, out, err, spawner = await live_run(short_tmp, tmp_path, client_bin, CANARY)
    assert code == 0, err
    acts = [m for m in spawner.child.requests if m["type"] == "act"]
    assert len(acts) == 1 and acts[0]["body"]["args"]["text"] == CANARY
    [journal] = Journals.built
    assert len(journal) == 0  # cleared at the session's end (T16)
    [entry] = journal.held[acts[0]["agent"]]
    assert entry.status == APPLIED and entry.location == LOCATION and entry.new_text == CANARY
    assert '"journal":"applied"' in out
    files = files_under(tmp_path, short_tmp)
    assert any(p.suffix == ".jsonl" for p in files), "the timing log must exist (not a vacuous scan)"
    control = tmp_path / "control.bin"
    for blob in planted():
        control.write_bytes(blob)
        assert leaks(control.read_bytes()), "the scanner must find every planted form"
    control.unlink()
    for path in files:
        assert leaks(path.read_bytes()) == [], path
    for record in caplog.records:
        shown = f"{record.getMessage()} {record.args!r} {record.exc_text or ''}"
        assert leaks(shown) == [], record.name


def test_crash_output_never_carries_journal_text(capsys: pytest.CaptureFixture[str]) -> None:
    """T10 (I3): an exception raised while the journal and an entry are in scope, through the CLI's writer."""
    journal = UndoJournal()
    entry = journal.record(make_act(text=CANARY), 1)
    assert entry is not None
    try:
        journal.settle("agt_a", "act_1", APPLIED, (0, -1))
        raise RuntimeError(f"settle failed for {entry!r} in {journal!r}")
    except RuntimeError:
        _write_crash("crash:\n", *sys.exc_info())  # type: ignore[arg-type]
    err = capsys.readouterr().err
    assert "settle failed" in err and leaks(err) == []


@pytest.mark.asyncio
async def test_private_run_latches_the_journal_to_the_app(short_tmp: Path, tmp_path: Path,
                                                          client_bin: Path) -> None:  # fmt: skip
    """T13 / I6 through run_cmd (kills M23)."""
    code, _, err, _ = await live_run(short_tmp, tmp_path, client_bin, "bread", private=True)
    assert code == 0, err
    [journal] = Journals.built
    assert journal.private_app == FIXTURE


@pytest.mark.asyncio
async def test_a_plain_run_has_no_private_latch(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    code, _, err, _ = await live_run(short_tmp, tmp_path, client_bin, "bread")
    assert code == 0, err
    assert Journals.built[0].private_app is None


@pytest.mark.asyncio
async def test_journal_text_never_reaches_a_model(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """T39 (I12): the canary is only in the journal; the planner request never holds it."""
    Journals.plant = True
    code, _, err, _ = await live_run(short_tmp, tmp_path, client_bin, "bread")
    assert code == 0, err
    assert Journals.built[0].held["agt_zz"][0].new_text == CANARY
    assert Recording.requests, "the planner was asked at least once"
    for request in Recording.requests:
        assert leaks(f"{request.system}\n{request.prompt}") == []


@pytest.mark.asyncio
async def test_rehearsal_journals_nothing(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """T16: Rehearsal sends no acts, so nothing is recorded."""
    spawner = FakeSpawner(fixture_client())
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin, spawn=spawner,
                    clock=FakeClock(), base_env={"HOME": str(tmp_path / "home")}, stdout=io.StringIO(),
                    stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False, provider=Recording([Text('put e7 "x" at end\n')]),
                                         model="fake-model", reply_grace_s=1.0),
                    read_phrase=lambda _prompt: "accepted")  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Add it", FIXTURE, False, False), cfg), 20)
    assert code == 0
    assert Journals.built and all(len(j) == 0 for j in Journals.built)
