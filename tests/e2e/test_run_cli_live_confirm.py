"""F183 e2e_fake: `hc run --live` with the real BrainServer, a fake spawner, an in-process fake client and the
confirm card on a real pseudo-terminal (os.openpty; tests/unit/session/pty_support.py). Offline: the phrase
reader is a fake, the client is a fake that answers `arm`, `observe` (a newer gen each time) and `act`
(verified); nothing is posted anywhere. The target is a browser (com.google.Chrome), so the gate uses no UI
language, as in the demo's "quit Chrome".
"""

import asyncio
import io
import json
import os
import signal
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

import hc.session.confirm as confirm_module
from e2e.support import FakeChild, FakeSpawner, forever, observation_for
from hc.cli import run_cmd
from hc.cli.live_phrase import Answer
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.safety.tickets import TicketIssuer
from hc.session import live_confirm
from hc.session import run_text as text
from hc.session.confirm import TIMEOUT_S
from hc.session.confirm_render import ACTION
from hc.session.confirm_terminal import TerminalPrompter
from hc.session.run_once import RunSettings
from unit.session.pty_support import Pty, close_pty, open_pty

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.asks_on]
CHROME = "com.google.Chrome"
HOSTS = frozenset({"com.apple.Terminal"})
TYPES = ("hello", "observe", "observation", "arm", "disarm", "arm_result", "act", "act_result")
QUIT = [Text("keys cmd+q\n"), Text("keys cmd+t\n")]


@dataclass
class Client:
    """The fake hc-client: every message it got (with the time the brain sent it), and how to answer."""

    arm: str = "armed"
    seen: list[dict[str, Any]] = field(default_factory=list)
    conn: Any = None
    observes: int = 0
    change: Callable[[dict[str, Any]], None] | None = None  # edits re-observations (focus moved, quit, ...)
    change_from: int = 1  # F051: the first observe `change` edits (0 the turn's, 1 the first step observe)
    app: str = CHROME  # the target the observations report
    send_button: bool = False  # adds a `Delete` button e5 (always_confirm.delete) to every observation

    def types(self) -> list[str]:
        return [m["type"] for m in self.seen]

    async def __call__(self, child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", TYPES
        self.conn = conn = await child.connect()
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            self.seen.append(message)
            if message["type"] == "arm":
                await conn.send({"agent": "agt_session", "id": "msg_armresult0001", "ts_ns": 1, "v": 1,
                                 "type": "arm_result", "body": {"reply_to": message["id"], "status": self.arm,
                                                                "reason": None}})  # fmt: skip
            elif message["type"] == "observe":
                app = {"bundle_id": self.app, "name": "App", "pid": 4242}
                reply = observation_for(message, "observation", app=app, gen=41 + self.observes)
                if self.send_button:
                    send = {**reply["body"]["elements"][0], "ref": "e5", "label": "Delete",
                            "fingerprint": "fp_00000000000000e5"}  # fmt: skip
                    reply["body"]["elements"].append(send)
                if self.observes >= self.change_from and self.change is not None:
                    self.change(reply["body"])
                self.observes += 1
                await conn.send(reply)
            elif message["type"] == "act":
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": None}})  # fmt: skip
        await forever()
        return None


@dataclass
class Run:
    code: int
    out: str
    err: str
    client: Client
    screen: str
    leaks: list[str]

    def acts(self) -> list[dict[str, Any]]:
        return [m for m in self.client.seen if m["type"] == "act"]

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(x) for x in self.out.splitlines() if x.startswith("{")]


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


Action = Callable[[Pty, Client], Awaitable[None]]


class Replans:
    """F067: the planner answers its first request with `script` and every re-plan with an empty turn (a
    declined card or a failed step re-plans now)."""

    name = "fake"
    url_hash = None

    def __init__(self, script: list[Text]) -> None:
        self.first, self.then, self.requests = FakeProvider(script), FakeProvider([]), 0

    def stream(self, request: Any) -> Any:
        self.requests += 1
        return (self.first if self.requests == 1 else self.then).stream(request)


async def live(short_tmp: Path, tmp_path: Path, client_bin: Path, at_card: Action | None, *,
               script: list[Text] = QUIT, client: Client | None = None, live_flag: bool = True,
               phrase: Answer = "accepted", prompter: Callable[[Pty], Any] | None = None) -> Run:  # fmt: skip
    fake = client or Client()
    pty = open_pty()
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client_bin,
                    spawn=FakeSpawner(fake), clock=FakeClock(), base_env={"HOME": "/Users/nobody"},
                    stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False, provider=Replans(script), model="fake-model",
                                         reply_grace_s=1.0),
                    read_phrase=lambda _: phrase, prompter=(prompter or (lambda p: p.prompter()))(pty),
                    confirm_clock=pty.clock)  # fmt: skip
    task = asyncio.create_task(run_task(RunArgs("Quit it", fake.app, live_flag), cfg))
    try:
        if at_card is not None:
            await pty.shown()
            await at_card(pty, fake)
        code = await asyncio.wait_for(task, 10)
        await asyncio.sleep(0.05)  # let the queue write its notice
    finally:
        task.cancel()
        screen = pty.text()
        leaks = close_pty(pty)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, fake, screen, leaks)


def typing(data: bytes) -> Action:
    async def act(pty: Pty, _: Client) -> None:
        pty.type(data)

    return act


# --- step 1: y -> re-observe -> one act -> result -----------------------------------------------------------


async def test_quit_yes(short_tmp: Path, tmp_path: Path, client_bin: Path,
                        monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    issued: list[Any] = []
    real_issue = TicketIssuer.issue

    def issue(self: TicketIssuer, grant: Any, *args: Any, **kwargs: Any) -> Any:
        issued.append(grant)
        return real_issue(self, grant, *args, **kwargs)

    monkeypatch.setattr(TicketIssuer, "issue", issue)
    answered: list[int] = []

    async def yes(pty: Pty, fake: Client) -> None:
        answered.append(len(fake.seen))
        pty.type(b"y\n")

    run = await live(short_tmp, tmp_path, client_bin, yes, script=[Text("keys cmd+q\n")])
    assert run.code == 0, run.err
    assert run.leaks == []
    card = run.screen
    why = "quits an app (always_confirm.quit)"
    assert card.count(ACTION + "keys cmd+q") == 1 and card.count(why) == 1
    assert card.index(ACTION + "keys cmd+q") < card.index(why) < card.index("│")  # trusted lines first
    types = run.client.types()
    assert types[:2] == ["arm", "observe"] and types.count("act") == 1
    assert types.index("observe", answered[0]) < types.index("act")  # the re-observe came after the answer
    assert [type(g).__name__ for g in issued] == ["ConfirmedDecision"]
    lines = run.out.splitlines()
    acting = next(i for i, x in enumerate(lines) if x.startswith("acting:"))
    assert lines[acting + 2] == "result: done (checked)"


# --- step 2: anything else cancels with zero acts -----------------------------------------------------------


async def eof(pty: Pty, _: Client) -> None:
    pty.type(b"\x04")


async def silence(pty: Pty, _: Client) -> None:
    pty.clock.advance(TIMEOUT_S)


@pytest.mark.parametrize(("at_card", "why"), [
    (typing(b"n\n"), "you said no"), (typing(b"Y \n"), "the answer wasn't y"),
    (typing(b"yes\n"), "the answer wasn't y"), (typing(b"\n"), "the answer wasn't y"),
    (eof, "the answer wasn't y"), (silence, "no answer in 30 s"),
], ids=["n", "Y-space", "yes", "empty", "eof", "silence"])  # fmt: skip
async def test_cancels(short_tmp: Path, tmp_path: Path, client_bin: Path, at_card: Action, why: str) -> None:
    run = await live(short_tmp, tmp_path, client_bin, at_card)
    # F067 security review (MEDIUM, LOW): cmd+q is a quit card (one-tap) and silence is a timeout, so every
    # cancel pauses the task (exit 11, the paused record) instead of re-planning
    assert run.code == text.EXIT_TURN, run.err
    # F051: the turn's and the declined step's own observe; never re-checked, cmd+t never reached, no re-plan
    assert run.acts() == [] and run.client.types().count("observe") == 2
    assert [r["why"] for r in run.records() if r["event"] == "paused"] == ["declined"]
    assert sum("declined: " + why in x for x in run.out.splitlines()) == 1
    assert [r["event"] for r in run.records()].count("declined") == 1
    assert run.leaks == []


async def test_piped_stdin_never_approves(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    read, write = os.pipe()
    try:
        os.write(write, b"y\n")

        def piped(pty: Pty) -> TerminalPrompter:
            return TerminalPrompter(clock=pty.clock, opener=pty.opener, stdin_fd=read,
                                    foreground=lambda fd: True)  # fmt: skip

        run = await live(short_tmp, tmp_path, client_bin, None, prompter=piped)
    finally:
        os.close(read)
        os.close(write)
    assert run.code == text.EXIT_TURN and run.acts() == []
    assert "Approve?" not in run.screen  # the card is never written
    assert sum("declined: couldn't confirm safely" in x for x in run.out.splitlines()) == 1


async def test_no_tty_never_approves(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    def no_tty(pty: Pty) -> TerminalPrompter:
        def opener() -> int:
            raise OSError("no /dev/tty")

        return TerminalPrompter(
            clock=pty.clock, opener=opener, stdin_fd=pty.slave, foreground=lambda fd: True
        )

    run = await live(short_tmp, tmp_path, client_bin, None, prompter=no_tty)
    assert run.code == text.EXIT_TURN and run.acts() == []


# --- step 3: stop while the card is up ----------------------------------------------------------------------


async def gesture(_: Pty, fake: Client) -> None:
    await fake.conn.send({"agent": "agt_session", "id": "msg_stopgesture01", "ts_ns": 1, "v": 1,
                          "type": "stop", "body": {"source": "gesture"}})  # fmt: skip


async def peer_lost(_: Pty, fake: Client) -> None:
    fake.conn.close()


@pytest.mark.parametrize(("at_card", "code"), [(gesture, text.EXIT_STOPPED), (peer_lost, 6)],
                         ids=["gesture", "peer_lost"])  # fmt: skip
async def test_stop_during_card(short_tmp: Path, tmp_path: Path, client_bin: Path, at_card: Action,
                                code: int) -> None:  # fmt: skip
    run = await live(short_tmp, tmp_path, client_bin, at_card)
    assert run.code == code, run.err
    assert run.acts() == [] and "Confirmation cancelled: stopped." in run.screen
    stops = [r for r in run.records() if r["event"] == "cancelled_by_stop"]
    assert len(stops) == 1 and stops[0]["tier"] == "must"
    assert run.leaks == []


async def test_sigint_during_card(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    """SIGINT is the run's interrupt (exit 130, F034), never an approval; the card is cancelled."""

    async def sigint(_: Pty, __: Client) -> None:
        os.kill(os.getpid(), signal.SIGINT)

    original = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        run = await live(short_tmp, tmp_path, client_bin, sigint)
    finally:
        signal.signal(signal.SIGINT, original)
    assert run.code == text.EXIT_INTERRUPTED and run.acts() == []


async def test_queue_is_registered_with_the_switch(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    registered: list[Any] = []
    real = run_cmd.StopSwitch.register_queue

    def spy(self: Any, queue: Any, emit: Any) -> None:
        registered.append(queue)
        real(self, queue, emit)

    monkeypatch.setattr(run_cmd.StopSwitch, "register_queue", spy)
    run = await live(short_tmp, tmp_path, client_bin, typing(b"n\n"))
    assert run.code == text.EXIT_TURN and len(registered) == 1  # F067 security review: a No on quit pauses


# --- step 6 / R6 c: the app changed during the card ---------------------------------------------------------


def moved_focus(body: dict[str, Any]) -> None:
    for e in body["elements"]:
        e["flags"] = [f for f in e["flags"] if f != "focused"]
    body["elements"][0]["flags"].append("focused")


def relaunched(body: dict[str, Any]) -> None:
    body["app"]["pid"] = 5151


@pytest.mark.parametrize(("change", "line"),
                         [(moved_focus, text.replanning(1, 1)), (relaunched, text.replanning(1, 1))],
                         ids=["focus-moved", "relaunched"])  # fmt: skip
async def test_app_changed_during_card(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                       change: Callable[[dict[str, Any]], None],
                                       line: str) -> None:  # fmt: skip
    # F051: observe 1 is the step's own (before the card); the change starts at the re-check after the answer
    run = await live(
        short_tmp, tmp_path, client_bin, typing(b"y\n"), client=Client(change=change, change_from=2)
    )
    # web-act: the changed app re-plans from a fresh look (the scripted planner then has nothing left)
    assert run.acts() == [] and run.err.count(f"[cli · com.google.Chrome] {line}") == 1, run.err
    assert run.client.types().count("observe") >= 3


async def test_a_relaunch_before_the_card_is_refused_by_the_step_observe(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    """F051: the step's own observe sees another process: refused before any card, no act, exit 11."""
    run = await live(short_tmp, tmp_path, client_bin, None, client=Client(change=relaunched, change_from=1))
    assert run.acts() == [] and "\u2502" not in run.screen
    assert run.client.types().count("observe") >= 2 and text.replanning(1, 1) in run.err  # web-act: re-plans


# --- R6 d: pasted `y⏎y⏎` at card 1 never approves card 2 ----------------------------------------------------


async def test_pasted_yy_does_not_approve_card_2(short_tmp: Path, tmp_path: Path, client_bin: Path) -> None:
    async def paste(pty: Pty, _: Client) -> None:
        pty.type(b"y\ny\n")
        await pty.shown(2)  # card 2 flushed what was left, then waits
        pty.clock.advance(TIMEOUT_S)

    run = await live(short_tmp, tmp_path, client_bin, paste, script=[Text("keys cmd+q\n"), Text("tap e5\n")],
                     client=Client(app="com.apple.Notes", send_button=True))  # fmt: skip
    assert len(run.acts()) == 1 and run.code == text.EXIT_TURN  # F067 security review: a timeout pauses
    assert sum("declined: no answer in 30 s" in x for x in run.out.splitlines()) == 1


# --- R6 f / step 8: Rehearsal and a refused arm build nothing -----------------------------------------------


@pytest.mark.parametrize("how", ["no-live", "wrong-phrase", "arm-refused"])
async def test_rehearsal_builds_no_card(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                        monkeypatch: pytest.MonkeyPatch, how: str) -> None:  # fmt: skip
    built: list[str] = []
    for owner, name in (
        (confirm_module.ConfirmQueue, "ConfirmQueue"),
        (live_confirm.LiveConfirm, "LiveConfirm"),
    ):
        real_init = owner.__init__

        def init(self: Any, *args: Any, _real: Any = real_init, _name: str = name, **kwargs: Any) -> None:
            built.append(_name)
            _real(self, *args, **kwargs)

        monkeypatch.setattr(owner, "__init__", init)
    asked: list[int] = []

    def prompter(pty: Pty) -> Any:
        asked.append(1)
        return pty.prompter()

    run = await live(short_tmp, tmp_path, client_bin, None, live_flag=how != "no-live",
                     phrase="wrong" if how == "wrong-phrase" else "accepted",
                     client=Client(arm="refused" if how == "arm-refused" else "armed"),
                     prompter=prompter)  # fmt: skip
    assert run.code == 0, run.err
    assert built == [] and run.acts() == [] and "Approve?" not in run.screen
    assert any(x.startswith("planned:") and "would ask you first" in x for x in run.out.splitlines())
