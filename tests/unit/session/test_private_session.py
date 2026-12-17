"""F042: Private mode in the Session (state, pre-check on both action paths, no warm-up) and in the turn."""

import ast
import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.claims import ClaimRegistry
from hc.core.clock import FakeClock
from hc.core.ids import ActionId, TurnId
from hc.core.refs import AppRef
from hc.observe.table import ElementTable, Row
from hc.safety import tickets
from hc.safety.gate import GateDecision, Mode, Outcome
from hc.safety.hard_deny import APP_TOUCHING, EXEMPT
from hc.safety.private_mode import PRIVATE
from hc.session import observe_text
from hc.session import run_once as run_once_mod
from hc.session import run_text as text
from hc.session.session import RUN_AGENT, Session, build_session
from hc.session.stop import StopSwitch
from hc.wire.codec import Observe
from unit.session.run_support import action, lines, observation, turn

HC = Path(__file__).resolve().parents[3] / "brain" / "hc"
NOTES = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")
PID = 4242
AT = AppRef(bundle_id="com.apple.Notes", pid=PID, name="Notes")
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=11, name="Safari")
ROWS = (Row("e1", "AXButton", "New Note", fingerprint="fp_00000000000000a1"),)
TABLE = ElementTable(7, "Notes", "Shopping", True, "ok", "ax_rich", ROWS)
ARGS: dict[Verb, dict[str, Any]] = {Verb.PUT: {"text": "hi"}, Verb.KEYS: {"combo": "tab"},
                                    Verb.LAUNCH: {"app": "Notes"}}  # fmt: skip


class Pool:
    def __init__(self) -> None:
        self.warms: list[str] = []

    def warm(self, job: str, **_: Any) -> None:
        self.warms.append(job)

    async def aclose(self) -> None:
        return None


def private_session(printed: list[str] | None = None, *, private: bool = True, pool: Any = None) -> Session:
    sink: list[str] = [] if printed is None else printed
    built = build_session(target=NOTES, self_bundle_ids=frozenset(), emit=sink.append, tickets=None,
                          clock=FakeClock(), ui_language="en", pool=pool, private=private,
                          stop=StopSwitch())  # fmt: skip
    assert isinstance(built, Session)
    built.printed = sink  # type: ignore[attr-defined]
    return built


def ready(printed: list[str]) -> Session:
    session = private_session(printed)
    assert session.claim_target() is None
    session.begin_turn(TABLE, frozenset({"e1"}), pid=PID, language="en")
    return session


def spy(session: Session) -> tuple[list[Any], list[Any]]:
    decided: list[Any] = []
    confirmed: list[Any] = []
    real = session.gate.decide

    async def decide(act: Any, ctx: Any) -> Any:
        decided.append(act)
        return await real(act, ctx)

    async def dispatch_confirmed(*a: Any) -> Any:
        confirmed.append(a)
        raise AssertionError("dispatch_confirmed must not be reached")

    session.gate.decide = decide  # type: ignore[method-assign]
    session._dispatcher.dispatch_confirmed = dispatch_confirmed  # type: ignore[method-assign]
    return decided, confirmed


def act(verb: Verb, app: AppRef = AT) -> Any:
    target = "e1" if verb in (Verb.TAP, Verb.PUT, Verb.PICK) else None
    return Action(id=ActionId.new(), agent=RUN_AGENT, app=app, verb=verb, target=target,
                  args=ARGS.get(verb, {}), turn=TurnId("trn_t"), line_no=1)  # fmt: skip


def denied(printed: list[str]) -> dict[str, Any]:
    records = [json.loads(p) for p in printed if p.startswith("{")]
    assert len(records) == 1
    return records[0]


# --- state ----------------------------------------------------------------------------------------------


def test_private_app_lives_on_the_session_and_its_context() -> None:
    session = private_session()
    assert session.private_app == "com.apple.Notes" == session.ctx.private_app
    with pytest.raises(AttributeError):
        session.private_app = None  # type: ignore[misc]
    off = private_session(private=False)
    assert off.private_app is None and off.ctx.private_app is None


@pytest.mark.parametrize("bad", [1, "yes", None])
def test_private_must_be_a_bool(bad: object) -> None:
    with pytest.raises(TypeError):
        Session(
            target=NOTES,
            self_bundle_ids=frozenset(),
            emit=print,
            private=bad,  # type: ignore[arg-type]
            stop=StopSwitch(),
        )


# --- the pre-check on submit ----------------------------------------------------------------------------


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
@pytest.mark.parametrize("app", [SAFARI, AppRef(bundle_id="COM.APPLE.NOTES", pid=PID, name="Notes"),
                                 AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"),
                                 AppRef(bundle_id="com.apple.Notes", pid=PID + 1, name="Notes")])  # fmt: skip
def test_submit_refuses_before_the_gate(verb: Verb, app: AppRef) -> None:
    printed: list[str] = []
    session = ready(printed)
    decided, _ = spy(session)
    result = asyncio.run(session.submit(act(verb, app)))
    assert result.event == "denied" and decided == []
    assert any(p.startswith(f"denied: {PRIVATE}  [cli · ") for p in printed)
    record = denied(printed)
    assert record["rule_ids"] == [PRIVATE] and record["outcome"] == "deny"
    assert "pid" not in record and "window" not in record
    assert str(PID) not in "\n".join(printed) and "Shopping" not in "\n".join(printed)


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
def test_between_turns_every_app_action_is_refused(verb: Verb) -> None:
    printed: list[str] = []
    session = ready(printed)
    session.end_turn()
    session.resolver.knows = lambda _ref: True  # type: ignore[method-assign]  # only the pid is at stake
    decided, _ = spy(session)
    asyncio.run(session.submit(act(verb)))
    assert decided == [] and denied(printed)["rule_ids"] == [PRIVATE]


@pytest.mark.parametrize("verb", sorted(APP_TOUCHING))
def test_the_private_app_with_the_turns_pid_reaches_the_gate(verb: Verb) -> None:
    printed: list[str] = []
    session = ready(printed)
    decided, _ = spy(session)
    asyncio.run(session.submit(act(verb)))
    assert len(decided) == 1
    assert all(PRIVATE not in r["rule_ids"] for r in (json.loads(p) for p in printed if p.startswith("{")))


@pytest.mark.parametrize("verb", sorted(EXEMPT))
def test_exempt_verbs_reach_the_gate(verb: Verb) -> None:
    session = ready([])
    decided, _ = spy(session)
    asyncio.run(session.submit(action(verb, None, app=SAFARI, text="x")))
    assert len(decided) == 1


def forged_grant(app: AppRef) -> tuple[Any, Any]:
    a = act(Verb.TAP, app)
    decision = GateDecision("dec_" + "0" * 24, a.id, RUN_AGENT, app, Mode.LIVE, Outcome.CONFIRM_MUST, None,
                            ("always_confirm.send",), (), 0.0)  # fmt: skip
    grant = tickets.ConfirmedDecision(decision, ClaimRegistry(), 0, lambda: True,
                                      _token=tickets._MINT_TOKEN)  # fmt: skip
    return grant, a


@pytest.mark.parametrize("app", [SAFARI, AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"),
                                 AppRef(bundle_id="com.apple.Notes", pid=PID + 1, name="Notes")])  # fmt: skip
def test_submit_confirmed_refuses_too(app: AppRef) -> None:
    printed: list[str] = []
    session = ready(printed)
    _, confirmed = spy(session)
    grant, a = forged_grant(app)
    result = asyncio.run(session.submit_confirmed(grant, a))
    assert result.event == "denied" and confirmed == []
    assert denied(printed)["rule_ids"] == [PRIVATE]


def test_off_mode_has_no_pre_check() -> None:
    session = private_session(private=False)
    assert session.claim_target() is None
    session.begin_turn(TABLE, frozenset({"e1"}), language="en")
    decided, _ = spy(session)
    asyncio.run(session.submit(act(Verb.TAP, AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"))))
    assert len(decided) == 1


# --- warm-up (F090 security review) ---------------------------------------------------------------------


def test_private_mode_skips_the_warm_up() -> None:
    pool = Pool()
    private_session(pool=pool).on_input_started()
    assert pool.warms == []
    private_session(pool=pool, private=False).on_input_started()
    assert pool.warms == ["planner", "decisions"]


# --- the turn -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_private_turn_plans_and_its_observe_carries_the_private_app() -> None:
    result = await turn(lines("tap e1", "keys tab", "done"), session=private_session())
    assert result.code == 0
    (sent,) = result.link.sent
    assert isinstance(sent, Observe) and sent.body.private_app == "com.apple.Notes"
    assert not any(PRIVATE in e["rule_ids"] for e in result.events)
    assert len(result.events) == 2  # `done` prints no event


@pytest.mark.asyncio
@pytest.mark.parametrize("pid", [None, 0, -1, 2**31])
async def test_an_unverified_pid_stops_the_turn_before_any_prompt(
    pid: int | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[Any] = []
    real = run_once_mod.build_planner_prompt
    monkeypatch.setattr(run_once_mod, "build_planner_prompt", lambda **kw: built.append(1) or real(**kw))
    reply = observation()
    reply = reply.model_copy(update={"body": reply.body.model_copy(
        update={"app": reply.body.app.model_copy(update={"pid": pid})})})  # fmt: skip
    result = await turn(lines("tap e1"), session=private_session(), reply=reply)
    assert result.code == observe_text.EXIT_PRIVATE == text.EXIT_PRIVATE == 14
    assert result.err == [observe_text.private_unverified("Notes")]
    assert built == [] and result.provider.pulls == 0 and not result.provider.closed and result.events == []


@pytest.mark.asyncio
async def test_off_mode_ignores_a_null_pid() -> None:
    reply = observation(app={"bundle_id": "com.apple.Notes", "name": "Notes", "pid": None})
    result = await turn(lines("done"), session=private_session(private=False), reply=reply)
    assert result.code == 0


# --- structure ------------------------------------------------------------------------------------------


def _calls(name: str) -> list[tuple[str, str]]:
    """(file under hc/, enclosing function) for every call to `name(` under brain/hc."""
    found: list[tuple[str, str]] = []
    for path in HC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                if getattr(node.func, "id", getattr(node.func, "attr", "")) == name:
                    found.append((path.relative_to(HC).as_posix(), fn.name))
    return found


def test_sender_is_built_only_by_the_session_and_hc_observe() -> None:
    assert sorted(set(_calls("Sender"))) == [("session/observe_once.py", "observe_once"),
                                             ("session/session.py", "sender")]  # fmt: skip


def test_the_sessions_gate_context_is_built_only_in_init() -> None:
    sites = {s for s in _calls("GateContext") if s[0].startswith("session/")}
    assert sites == {("session/session.py", "__init__")}
    assert not [s for s in _calls("replace") if s[0].startswith("session/") and "ctx" in s[1]]


def test_nothing_reads_hc_private_app_from_the_environment() -> None:
    for path in HC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and node.value == "HC_PRIVATE_APP":
                assert path.relative_to(HC).as_posix() == "cli/spawn.py", path  # written for the child only
    spawn = (HC / "cli" / "spawn.py").read_text(encoding="utf-8")
    tree = ast.parse(spawn)
    for node in ast.walk(tree):
        slice_ = getattr(node, "slice", None)
        if (
            isinstance(node, ast.Subscript)
            and isinstance(slice_, ast.Constant)
            and slice_.value == "HC_PRIVATE_APP"
        ):
            assert isinstance(node.ctx, ast.Store)  # assigned into the child's env, never read
        if isinstance(node, ast.Call) and any(
            isinstance(a, ast.Constant) and a.value == "HC_PRIVATE_APP" for a in node.args
        ):
            raise AssertionError("HC_PRIVATE_APP is never passed to a call (no os.environ.get / getenv)")
