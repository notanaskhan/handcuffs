"""F194 rig: an armed Live Chrome session driven through `Session.submit` / `submit_confirmed` directly.

Offline: a StepLink-style client for acts (every act `verified`), a scripted step observer (`fresh(i)` gives
the elements of step observe number i, 1-based; None: no answer), FakeClock, the session's real Gate,
Dispatcher, ticket issuer and ActSender. Cards go through the real ConfirmQueue with a scripted prompter.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from hc.act.dispatcher import Dispatched
from hc.act.journal import UndoJournal
from hc.core.action import Action, Verb
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.observe.table import ElementTable
from hc.safety import omnibox_pins
from hc.safety.gate import GateDecision, Outcome
from hc.safety.labels import Labels
from hc.safety.search_return import search_kind
from hc.safety.tickets import ConfirmedDecision, TicketKeys
from hc.session.act_send import ActSender
from hc.session.confirm import ConfirmQueue, ConfirmRequest
from hc.session.session import CLI_RUN_PROFILE, Session
from hc.session.stop import StopSwitch
from hc.wire.codec import Act
from hc.wire.outbox import ActOutbox
from unit.safety.search_support import CHROME_LABEL, SYNTHETIC_PINS
from unit.session.run_support import action, element, observation
from unit.session.step_support import ARM, StepLink

PID = 4242
CHROME = AppRef(bundle_id="com.google.Chrome", pid=PID, name="Google Chrome")
FIXTURE = AppRef(bundle_id="dev.hcfixture.FixtureApp", pid=PID, name="FixtureApp")
SENDS_ON = replace(CLI_RUN_PROFILE, sends=True, spends=False)  # Spends stays off (F188: all on by default)
# F188: the pre-F188 run profile (Reads, Types on; Sends, Spends off) for rows whose point is a label off
LABELS_OFF = replace(CLI_RUN_PROFILE, sends=False, spends=False)
ALL_ON = replace(CLI_RUN_PROFILE, sends=True, spends=True)  # a Return that sends asks (Spends off denies it)
BAR, WEB, POST, PLAIN = (
    "fp_00000000000000e3",
    "fp_000000000000000a",
    "fp_000000000000000c",
    "fp_0000000000000005",
)
EDIT = ("enabled", "editable")
FOCUS = ("enabled", "editable", "focused")


def bar(focused: bool = False, value: str = "", **kw: Any) -> dict[str, Any]:
    e = element("e3", "AXTextField", CHROME_LABEL, flags=FOCUS if focused else EDIT, fp=BAR, value=value)
    e.update(kw)
    return e


def web(focused: bool = True) -> dict[str, Any]:
    flags = ("enabled", "focused") if focused else ("enabled",)
    return element("e10", "AXWebArea", "Page", flags=flags, fp=WEB, in_web=True)


def post(focused: bool = False) -> dict[str, Any]:
    flags = ("enabled", "focused") if focused else ("enabled",)
    return element("e12", "AXButton", "Post", flags=flags, fp=POST, in_web=True)


def plain(focused: bool = False) -> dict[str, Any]:
    flags = ("enabled", "focused") if focused else ("enabled",)
    return element("e5", "AXButton", "Weather", flags=flags, fp=PLAIN, in_web=True)


def screen(*, bar_focus: bool = False, value: str = "", focus: str = "web") -> list[dict[str, Any]]:
    """The Chrome window: address bar e3, web area e10, a Post button e12, a plain web button e5."""
    return [bar(bar_focus, value), web(focus == "web"), post(focus == "post"), plain(focus == "plain")]


TURN = screen()  # the address bar not focused, value ""; the web content focused


def pins(monkeypatch: Any) -> None:
    """Chrome's address bar pinned (production PINS is empty until the B1 probe; ADR 0052)."""
    monkeypatch.setattr(omnibox_pins, "PINS", SYNTHETIC_PINS)
    assert any(p.bundle_id == CHROME.bundle_id and p.label == CHROME_LABEL for p in omnibox_pins.PINS)


class Prompter:
    def __init__(self, answer: bytes) -> None:
        self.answer, self.shown = answer, []  # type: ignore[var-annotated]

    async def ask(self, show: Any, request: Any = None) -> bytes:
        self.shown.append(show(80))
        return self.answer


class Rig:
    def __init__(
        self,
        fresh: Callable[[int], list[dict[str, Any]] | None],
        *,
        turn: list[dict[str, Any]] = TURN,
        target: AppRef = CHROME,
        labels: Labels = SENDS_ON,
        live: bool = True,
    ) -> None:
        self.printed: list[str] = []
        self.target, self.fresh, self.observes = target, fresh, 0
        keys = TicketKeys()
        keys.new_session()
        switch = StopSwitch()
        self.link = StepLink(observation(elements=turn))
        sender = ActSender(
            send=self.link.send,
            stopped=switch.is_stopped,
            clock=FakeClock(),
            outbox=ActOutbox(),
            arm_id=lambda: ARM,
            emit=self.printed.append,
            timeout_s=1.0,
            journal=UndoJournal(),
        )
        self.link.sender = sender
        self.session = Session(
            target=target,
            self_bundle_ids=frozenset(),
            emit=self.printed.append,
            tickets=keys.issuer(),
            clock=FakeClock(),
            ui_language="en",
            stop=switch,
            live=(lambda: True) if live else (lambda: False),
            acts=sender,
        )
        self.session.ctx = replace(self.session.ctx, labels=labels)
        assert self.session.claim_target() is None
        body = self._body(turn, 0)
        table = replace(ElementTable.from_observation(body), app_name=target.name)
        self.session.begin_turn(table, frozenset(r.ref for r in table.rows), pid=PID, language="en")
        self.session.steps.observe = self._observe
        self.kinds: list[tuple[str, str | None]] = []  # (combo, search_kind) at each keys gate decision
        self.bound: list[str | None] = []  # resolver.focused() label at each gate decision
        self._spy_gate()

    def _body(self, elements: list[dict[str, Any]], i: int) -> Any:
        app = {"bundle_id": self.target.bundle_id, "name": self.target.name, "pid": PID}
        return observation(elements=elements, app=app).body.model_copy(update={"gen": 41 + i})

    async def _observe(self, _action: Any = None) -> Any:
        self.observes += 1
        elements = self.fresh(self.observes)
        return None if elements is None else self._body(elements, self.observes)

    def _spy_gate(self) -> None:
        real = self.session.gate.decide

        async def decide(act: Action, ctx: Any) -> Any:
            focus = self.session.resolver.focused()
            self.bound.append(None if focus is None else focus.label)
            if act.verb is Verb.KEYS:
                self.kinds.append(
                    (act.args["combo"], search_kind(act.args["combo"], focus, True, self.target.bundle_id))
                )
            return await real(act, ctx)

        self.session.gate.decide = decide  # type: ignore[method-assign]

    def act(self, verb: Verb, target: str | None = None, **args: Any) -> Action:
        return action(verb, target, app=self.target, **args)

    async def submit(self, verb: Verb, target: str | None = None, **args: Any) -> tuple[Action, Dispatched]:
        a = self.act(verb, target, **args)
        return a, await self.session.submit(a)

    async def card(self, a: Action, done: Dispatched, answer: bytes = b"y\n") -> Dispatched | None:
        """The held decision's card through a real ConfirmQueue; a Yes goes to `submit_confirmed`."""
        decision = done.decision
        assert isinstance(decision, GateDecision) and decision.outcome is Outcome.CONFIRM_MUST
        self.prompter = Prompter(answer)
        request = ConfirmRequest(
            agent=a.agent,
            app=decision.app,
            target_label="",
            action=a,
            action_id=decision.action_id,
            decision_id=decision.decision_id,
            rule_ids=decision.rule_ids,
            turn_id=a.turn,
        )  # type: ignore[arg-type]
        got = await ConfirmQueue(self.prompter).confirm(
            decision, request, self.session.claims, waited=self.session.mark_waited
        )
        if type(got) is not ConfirmedDecision:
            return None
        return await self.session.submit_confirmed(got, a)

    def acts(self) -> list[Act]:
        return self.link.act_messages()

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.printed if line.startswith("{")]


def rules(done: Dispatched) -> tuple[str, ...]:
    return () if done.decision is None else tuple(done.decision.rule_ids)


def reasons(done: Dispatched) -> tuple[str, ...]:
    return () if done.decision is None else tuple(done.decision.reasons)
