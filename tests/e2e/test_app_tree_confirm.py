"""F153 e2e_fake (contract Rev 2 R1, Rev 2.1 R8): the confirmation pop-up through the real app tree.

`hc session` (run_session → AppTasks.run → run_one) with the real BrainServer, the e2e FakeSpawner and an
in-process fake client that answers `observe` and `act`; the test plays the menu-bar app over the app channel.
App trees are Rehearsal until F120, so the tree's two F120 seams are overridden **on the instance only**
(`tree.live`, `tree.act_sender`; guardrail G-C6 keeps production literal): `session_cmd.Tree` is wrapped by a
factory that builds the real Tree and sets the two attributes. The fake client accepts the act's ticket
without an arm handshake (the real client would refuse an unarmed act: F036). Nothing is posted anywhere."""

import asyncio
import contextlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from e2e.app_side import AppSide
from e2e.support import FakeChild, FakeSpawner, FreshOnly, forever, observation_for
from hc.cli import session_cmd
from hc.cli.session_cmd import run_session
from hc.providers.fake import Text
from hc.session.act_send import ActSender, UndoJournal
from hc.session.confirm_types import COUNTDOWN_S, TIMEOUT_S
from unit.session.support import FakeAsyncClock

# ADR 0067: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.asks_on]
TARGET = "com.apple.Notes"  # the target (a non-browser: the label stage knows its buttons)
TYPES = ("hello", "observe", "observation", "act", "act_result", "task_cancel", "task_cancelled")


@dataclass
class Client:
    """The fake hc-client: answers observe (a newer gen each time, with Delete e5 and Archive e10) and act."""

    seen: list[dict[str, Any]] = field(default_factory=list)
    conn: Any = None
    observes: int = 0

    def acts(self) -> list[dict[str, Any]]:
        return [m for m in self.seen if m["type"] == "act"]

    async def __call__(self, child: FakeChild) -> int | None:
        child.capabilities, child.tap, child.types = ("stop_tap",), "ok", TYPES
        self.conn = conn = await child.connect()
        while True:
            try:
                message = await conn.recv(timeout=60)
            except Exception:
                break
            self.seen.append(message)
            if message["type"] == "observe":
                app = {"bundle_id": TARGET, "name": "Notes", "pid": 4242}
                reply = observation_for(message, "observation", app=app, gen=41 + self.observes)
                first = reply["body"]["elements"][0]
                reply["body"]["elements"] += [
                    {**first, "ref": "e5", "label": "Delete", "fingerprint": "fp_00000000000000e5"},
                    {**first, "ref": "e10", "label": "Archive", "fingerprint": "fp_0000000000000e10"},
                ]
                self.observes += 1
                await conn.send(reply)
            elif message["type"] == "task_cancel":  # F185: the client's ack, nothing held
                body = {"task_seq": message["body"]["task_seq"], "released": 0, "failed": 0, "hold": "none"}
                await conn.send({"agent": message["agent"], "body": body, "id": "msg_" + "c" * 16, "ts_ns": 2,
                                 "type": "task_cancelled", "v": 1})  # fmt: skip
            elif message["type"] == "act":
                await conn.send({"agent": message["agent"], "id": "msg_actresult0001", "ts_ns": 1, "v": 1,
                                 "type": "act_result",
                                 "body": {"action_id": message["body"]["action_id"], "status": "verified",
                                          "reason": None, "ax_error": None, "readback": None, "act_us": 1200,
                                          "verify_us": 300, "range": None, "via": None}})  # fmt: skip
        await forever()
        return None

    async def gesture(self) -> None:
        await self.conn.send({"agent": "agt_session", "id": "msg_stopgesture01", "ts_ns": 1, "v": 1,
                              "type": "stop", "body": {"source": "gesture"}})  # fmt: skip


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


@pytest.fixture
def live_tree(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """F120's two seams, overridden on the instance the tree's own run builds (never in production code).
    Returns the trees built, so a test can look at their switch."""
    real = session_cmd.Tree
    trees: list[Any] = []

    def make(cfg: Any, switch: Any) -> Any:
        tree = real(cfg, switch)

        def act_sender(link: Any) -> ActSender:
            return ActSender(stopped=switch.is_stopped, clock=cfg.clock, outbox=link.outbox,
                             arm_id=lambda: "msg_testarm00001", emit=lambda _: None, timing=link.timing,
                             journal=UndoJournal())  # fmt: skip

        tree.live = lambda: True
        tree.act_sender = act_sender
        trees.append(tree)
        return tree

    monkeypatch.setattr(session_cmd, "Tree", make)
    return trees


class Run:
    def __init__(self, short_tmp: Path, tmp_path: Path, client_bin: Path, script: list[Text]) -> None:
        self.side = AppSide()
        self.client = Client()
        self.clock = FakeAsyncClock()
        self.planner = FreshOnly(script)  # F067: a declined card re-plans; re-plans get an empty turn
        self.cfg = self.side.config(short_tmp, tmp_path, client_bin, FakeSpawner(self.client),
                                    provider=self.planner, confirm_clock=self.clock)  # fmt: skip
        self.order: list[str] = []
        self.task: asyncio.Task[int] | None = None

    async def start(self, text: str = "Clean it up") -> dict[str, Any]:
        self.task = asyncio.get_running_loop().create_task(run_session(self.cfg))
        await self.until("state", phase="ready")
        self.side.send("task", text=text, app=TARGET)
        show = await self.until("confirm_show")
        body: dict[str, Any] = show["body"]
        return body

    async def until(self, kind: str, **match: Any) -> dict[str, Any]:
        while True:
            message = await self.side.recv()
            self.order.append(message["type"])
            if message["type"] == kind and all(message["body"].get(k) == v for k, v in match.items()):
                return message

    async def shown(self, card: dict[str, Any]) -> None:
        self.side.send("confirm_view", card=card["card"], state="shown")
        await asyncio.sleep(0.05)  # the brain reads it

    async def answer(self, card: dict[str, Any], answer: str) -> None:
        self.clock.advance(0.6)
        self.side.send("confirm_reply", card=card["card"], action_id=card["action_id"],
                       decision_id=card["decision_id"], answer=answer)  # fmt: skip

    async def close(self) -> None:
        self.side.send("bye")
        if self.task is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.task, 5)
        await self.side.close(self.cfg)


async def test_yes_on_the_pop_up_sends_exactly_one_act(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None
) -> None:
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n")])
    try:
        card = await run.start()
        assert card["tier"] == "must" and card["action"] == "tap e5" and card["target"] == "Delete"
        assert run.client.acts() == []
        await run.shown(card)
        await run.answer(card, "yes")
        close = await run.until("confirm_close")
        result = await run.until("result")
        assert close["body"] == {"card": card["card"], "reason": "approved"}
        # The bar's progress feed reads Rehearsal records only: a Live tree's `held` / `ready` records count
        # as `internal` until F120 teaches it Live (hand-off). The act went out, once, after the Yes.
        assert result["body"]["reason"] == "internal" and result["body"]["outcome"] == "failed"
        assert len(run.client.acts()) == 1
    finally:
        await run.close()


@pytest.mark.parametrize(("answer", "reason"), [("no", "declined"), ("expired", "confirm_timeout")])
async def test_no_or_the_apps_expiry_sends_nothing(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None, answer: str, reason: str
) -> None:
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n"), Text("tap e10\n")])
    try:
        card = await run.start()
        await run.shown(card)
        await run.answer(card, answer)
        result = await run.until("result")
        assert (result["body"]["outcome"], result["body"]["reason"]) == ("cancelled", reason)
        assert run.client.acts() == []
        # F067 security review (MEDIUM, LOW): a No on Send or the app's expiry pauses the task, never
        # re-plans; tap e10 after the card is never gated
        assert run.planner.replans == 0
    finally:
        await run.close()


async def test_silence_times_out(short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None) -> None:
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n")])
    try:
        card = await run.start()
        await run.shown(card)
        run.clock.advance(TIMEOUT_S)
        result = await run.until("result")
        assert (result["body"]["outcome"], result["body"]["reason"]) == ("cancelled", "confirm_timeout")
        # F067 security review (LOW): a timeout pauses (absence isn't a decision), never re-plans
        assert run.client.acts() == [] and run.planner.replans == 0
    finally:
        await run.close()


async def test_a_heads_up_goes_ahead_after_three_silent_visible_seconds(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T2d-e2e (Rev 2 R1): the heads-up path through the real tree; mutant M35 (no live=tree.live) fails
    it. F187: no default rule makes a heads-up any more, so the F044 one is put back for Archive here."""
    from guardrails.action_path_drivers import restore_heads_up

    restore_heads_up(monkeypatch)
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e10\n")])
    try:
        card = await run.start()
        assert card["tier"] == "heads_up" and card["limit_ms"] == 3000
        await run.shown(card)
        run.clock.advance(COUNTDOWN_S)
        close = await run.until("confirm_close")
        result = await run.until("result")
        assert (
            close["body"]["reason"] == "expiry" and result["body"]["reason"] == "internal"
        )  # F120: Live feed
        assert len(run.client.acts()) == 1
    finally:
        await run.close()


# --- stop while the card is up (T4a; Rev 2.1 R8: confirm_close{stopped} before `ended`) ---------------------


async def _stop_by(run: Run, how: str) -> None:
    if how == "gesture":
        await run.client.gesture()
    elif how == "channel":
        run.side.send("stop")
    elif how == "lost":
        run.client.conn.close()


@pytest.mark.timing  # a wall-clock bound (ADR 0029: the serial pass)
@pytest.mark.parametrize("how", ["gesture", "channel", "lost"])
async def test_a_stop_closes_the_card_as_stopped_before_ended(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None, how: str
) -> None:
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n")])
    try:
        card = await run.start()
        await run.shown(card)
        loop = asyncio.get_running_loop()
        start = loop.time()
        await _stop_by(run, how)
        close = await run.until("confirm_close")
        took = loop.time() - start
        await run.until("ended")
        assert close["body"] == {"card": card["card"], "reason": "stopped"}
        assert run.order.index("confirm_close") < run.order.index("ended")
        assert took < 1.0  # generous on a loaded machine; the brain does no waiting of its own on this path
        assert run.client.acts() == []
    finally:
        await run.close()


# --- voice and typed "yes" never answer a card (TN1) --------------------------------------------------------


async def test_a_typed_yes_task_or_a_listen_never_answers_the_card(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: None
) -> None:
    """TN1 after F185: a voice `listen` while a card is up is relayed only (never an answer); a `task "yes"`
    (the app refuses it while a card is up; here sent anyway) replaces the task: the card is cancelled as
    `replaced`, never approved, and nothing is acted."""
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n")] * 2)
    try:
        card = await run.start()
        await run.shown(card)
        run.clock.advance(1.0)
        run.side.send("listen", id="utt_A1b2C3d4E5f6G7h8", op="start", app=TARGET)
        await asyncio.sleep(0.1)
        assert run.client.acts() == [] and "confirm_close" not in run.order
        run.side.send("task", text="yes", app=TARGET)
        close = await run.until("confirm_close")
        result = await run.until("result", task=card["task"])
        assert close["body"]["reason"] == "replaced"
        assert (result["body"]["outcome"], result["body"]["reason"]) == ("stopped", "replaced")
        assert run.client.acts() == []
    finally:
        await run.close()


async def test_without_the_seams_an_app_tree_shows_no_card(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    """Production today (no F120): a confirm-class step is a Rehearsal would-ask; no card, nothing sent."""
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n")])
    try:
        run.task = asyncio.get_running_loop().create_task(run_session(run.cfg))
        await run.until("state", phase="ready")
        run.side.send("task", text="Delete it", app=TARGET)
        progress = await run.until("progress")
        result = await run.until("result")
        assert progress["body"]["kind"] == "would_ask" and result["body"]["outcome"] == "done"
        assert "confirm_show" not in run.order and run.client.acts() == []
    finally:
        await run.close()


# --- per-task queues leave with their task (R14 c) ----------------------------------------------------------


async def test_each_task_unregisters_its_queue(short_tmp: Path, tmp_path: Path, client_bin: Path,
                                               live_tree: list[Any]) -> None:  # fmt: skip
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n")] * 3)
    try:
        for n in range(3):
            card = await (run.start() if n == 0 else _next(run))
            await run.shown(card)
            await run.answer(card, "no")
            await run.until("result")
            await run.until("state", phase="ready")
        (tree,) = live_tree
        assert tree.switch._queues == [] and tree.tasks.prompter is None
    finally:
        await run.close()


async def _next(run: Run) -> dict[str, Any]:
    run.side.send("task", text="Clean it up", app=TARGET)
    show = await run.until("confirm_show")
    body: dict[str, Any] = show["body"]
    return body


# --- T4b (F185 merge): a replaced task's card dies with it; the new task's card is fresh (S-7a) ------------


async def test_a_replacement_cancels_the_card_and_never_approves_it(
    short_tmp: Path, tmp_path: Path, client_bin: Path, live_tree: list[Any]
) -> None:
    run = Run(short_tmp, tmp_path, client_bin, [Text("tap e5\n")] * 2)
    try:
        card = await run.start()
        await run.shown(card)
        run.clock.advance(1.0)  # A's card is armed in the brain: a yes would count now
        run.side.send("task", text="Archive it instead", app=TARGET)  # B replaces A (L18)
        close = await run.until("confirm_close")
        assert close["body"] == {"card": card["card"], "reason": "replaced"}
        result = await run.until("result", task=card["task"])
        assert (result["body"]["outcome"], result["body"]["reason"]) == ("stopped", "replaced")
        # A late yes for A's card (the user clicked as B arrived) never approves anything.
        run.side.send("confirm_reply", card=card["card"], action_id=card["action_id"],
                      decision_id=card["decision_id"], answer="yes")  # fmt: skip
        fresh = (await run.until("confirm_show"))["body"]
        assert fresh["card"] != card["card"] and fresh["task"] != card["task"]
        assert fresh["action_id"] != card["action_id"] and fresh["decision_id"] != card["decision_id"]
        assert run.client.acts() == []  # nothing of A, and B's card is still unanswered
        await run.shown(fresh)
        await run.answer(fresh, "no")
        final = await run.until("result", task=fresh["task"])
        assert final["body"]["reason"] == "declined" and run.client.acts() == []
        (tree,) = live_tree
        assert tree.switch._queues == []  # both tasks' queues left the switch
    finally:
        await run.close()
