"""F030: the Session (one Gate, claims, fence tag, profile) and its one path to the dispatcher."""

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest

from e2e.support import TAG
from hc.core import browsers as browsers_mod
from hc.core.action import Verb
from hc.core.ids import AgentId
from hc.core.refs import AgentRef, AppRef
from hc.observe.table import ElementTable, Row
from hc.safety import hard_deny, risk
from hc.safety.gate import Mode
from hc.session import run_text as text
from hc.session import session as session_mod
from hc.session.session import CLI_RUN_PROFILE, CLIENT_BUNDLE_ID, RUN_AGENT, UNKNOWN_REF, build_session
from hc.session.stop import StopSwitch
from unit.session.run_support import NOTES, action, new_session

ROWS = (
    Row("e1", "AXButton", "New Note", fingerprint="fp_00000000000000a1"),
    Row("e2", "AXButton", "Send", fingerprint="fp_00000000000000a2"),
    Row("e3", "AXButton", "Delete", fingerprint="fp_00000000000000a3"),
)
TABLE = ElementTable(7, "Notes", "Shopping", True, "ok", "ax_rich", ROWS)


def ready(lines: list[str], shown: frozenset[str] = frozenset({"e1"})) -> Any:
    session = new_session(lines)
    assert session.claim_target() is None
    session.begin_turn(TABLE, shown, language="en")
    return session


def spy_decide(session: Any) -> list[Any]:
    calls: list[Any] = []
    real = session.gate.decide

    async def decide(act: Any, ctx: Any) -> Any:
        calls.append(act)
        return await real(act, ctx)

    session.gate.decide = decide
    return calls


def test_run_profile_has_all_four_labels_on() -> None:
    """F188 (L15 amended): Reads, Types, Sends and Spends on; Sends and Spends behind one tap."""
    labels = CLI_RUN_PROFILE
    assert (labels.reads, labels.types, labels.sends, labels.spends) == (True, True, True, True)
    assert labels.agent == RUN_AGENT and str(RUN_AGENT.id) == "agt_cli"
    session = new_session()
    assert session.labels is CLI_RUN_PROFILE and session.ctx.labels is CLI_RUN_PROFILE


def test_one_prebuilt_gate_context_and_one_gate() -> None:
    session = new_session(hosts=frozenset({"com.apple.Terminal"}))
    assert session._dispatcher._gate is session.gate
    assert not hasattr(session, "dispatcher")  # no public handle (security review LOW)
    ctx = session.ctx
    assert ctx.mode is Mode.REHEARSAL and ctx.resolver is session.resolver and ctx.claims is session.claims
    assert ctx.allowed_apps == (NOTES,) and ctx.decision is None
    assert ctx.self_bundle_ids == frozenset({CLIENT_BUNDLE_ID, "com.apple.Terminal"})


BROWSERS = ["com.apple.Safari", "com.google.Chrome", "org.mozilla.firefox", "company.thebrowser.Browser",
            "com.microsoft.edgemac", "com.brave.Browser", "com.operasoftware.Opera", "com.vivaldi.Vivaldi",
            "COM.APPLE.SAFARI"]  # fmt: skip


@pytest.mark.parametrize("bundle", BROWSERS)
def test_a_browser_target_gets_no_ui_language(bundle: str) -> None:
    # Web pages carry their own language: a browser target counts as non-English (security review LOW).
    session = new_session(target=AppRef(bundle_id=bundle, pid=None, name="Browser"), language="en")
    assert session.ctx.ui_language is None


def test_other_targets_keep_the_test_seams_language_until_the_first_turn() -> None:
    # F179 (b): the constructor argument is a test seam only; begin_turn replaces it with the app's own.
    session = new_session(language="en-IN")
    assert session.ctx.ui_language == "en-IN"
    session.begin_turn(TABLE, frozenset({"e1"}), language="de")
    assert session.ctx.ui_language == "de"


def test_new_tag_is_called_exactly_once_per_session(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def tag() -> str:
        calls.append(1)
        return "abcdef012345"

    monkeypatch.setattr(session_mod, "new_tag", tag)
    session = new_session()
    assert calls == [1] and session.tag == "abcdef012345" != TAG


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", ["e2", "e3", "e99"])
async def test_unknown_or_trimmed_ref_is_refused_before_the_gate(ref: str) -> None:
    lines: list[str] = []
    session = ready(lines)
    calls = spy_decide(session)
    done = await session.submit(action(Verb.TAP, ref))
    assert done.event == "denied" and done.decision is None and calls == []
    human, record = lines
    assert human.startswith(f"denied: {UNKNOWN_REF}  [cli · Notes] tap {ref}")
    data = json.loads(record)
    assert (data["agent"], data["app"], data["rule_ids"]) == ("agt_cli", "com.apple.Notes", [UNKNOWN_REF])


@pytest.mark.asyncio
async def test_shown_ref_goes_through_the_gate() -> None:
    lines: list[str] = []
    session = ready(lines)
    calls = spy_decide(session)
    done = await session.submit(action(Verb.TAP, "e1"))
    assert done.event == "planned" and len(calls) == 1 and done.act is None


@pytest.mark.asyncio
async def test_confirmed_path_has_the_same_ref_check() -> None:
    lines: list[str] = []
    session = ready(lines)
    seen: list[Any] = []

    async def confirmed(*args: Any) -> Any:
        seen.append(args)
        raise AssertionError("dispatch_confirmed must not run for an unknown ref")

    session._dispatcher.dispatch_confirmed = confirmed
    done = await session.submit_confirmed(object(), action(Verb.TAP, "e2"))  # type: ignore[arg-type]
    assert done.event == "denied" and seen == [] and UNKNOWN_REF in lines[0]


@pytest.mark.asyncio
async def test_confirmed_path_with_a_forged_grant_is_denied_bad_input() -> None:
    lines: list[str] = []
    session = ready(lines)
    done = await session.submit_confirmed(object(), action(Verb.TAP, "e1"))  # type: ignore[arg-type]
    assert done.event == "denied" and lines[0].startswith("denied: gate.bad_input")


@pytest.mark.asyncio
async def test_hold_stops_every_dispatch_until_released() -> None:
    lines: list[str] = []
    session = ready(lines)
    session.hold()
    assert session.held
    pending = asyncio.ensure_future(session.submit(action(Verb.SAY, text="hi")))
    await asyncio.sleep(0.02)
    assert not pending.done() and lines == []
    session.release_hold()
    assert (await pending).event == "planned" and not session.held


@pytest.mark.asyncio
async def test_one_action_at_a_time_per_agent() -> None:
    session = ready([])
    active, peak = [0], [0]
    real = session.gate.decide

    async def decide(act: Any, ctx: Any) -> Any:
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        await asyncio.sleep(0.02)
        try:
            return await real(act, ctx)
        finally:
            active[0] -= 1

    session.gate.decide = decide
    first, second = action(Verb.SAY, n=1, text="a"), action(Verb.SAY, n=2, text="b")
    results = await asyncio.gather(session.submit(first), session.submit(second))
    assert [r.event for r in results] == ["planned", "planned"] and peak[0] == 1


def test_claim_conflict_is_a_fixed_message_without_ids() -> None:
    session = new_session()
    other = AgentRef(id=AgentId("agt_other7"), name="Mallory")
    session.claims.claim(other, NOTES)
    refused = session.claim_target()
    assert refused is not None and refused.code == text.EXIT_CLAIM == 12
    assert refused.stderr == text.CLAIM_CONFLICT
    assert "agt_" not in refused.stderr and "Mallory" not in refused.stderr
    session.release_target()  # not ours: leaves the other agent's claim alone
    assert session.claims.holder("com.apple.Notes") == other


def test_claim_is_taken_and_released() -> None:
    session = new_session()
    assert session.claim_target() is None and session.holds_target()
    session.release_target()
    assert session.claims.holder("com.apple.Notes") is None


@pytest.mark.parametrize("bundle", ["com.apple.Terminal", "COM.APPLE.TERMINAL", CLIENT_BUNDLE_ID,
                                    "dev.handcuffs"])  # fmt: skip
def test_self_target_is_refused_at_start(bundle: str) -> None:
    target = AppRef(bundle_id=bundle, pid=None, name="Host")
    got = build_session(target=target, self_bundle_ids=frozenset({"com.apple.Terminal"}), emit=print,
                        stop=StopSwitch(), tickets=None)  # fmt: skip
    assert not isinstance(got, session_mod.Session)
    assert (got.code, got.stderr) == (8, text.SELF_TARGET)


@pytest.fixture
def corrupt_rules(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(hard_deny, "_read_default", lambda: "version = 2\n")
    hard_deny.default_rules.cache_clear()
    yield
    hard_deny.default_rules.cache_clear()
    risk.default_rules.cache_clear()


def test_corrupt_rules_fail_at_start_with_exit_10(corrupt_rules: None) -> None:
    got = build_session(
        target=NOTES, self_bundle_ids=frozenset(), emit=print, stop=StopSwitch(), tickets=None
    )
    assert not isinstance(got, session_mod.Session)
    assert (got.code, got.stderr) == (10, text.RULES_BROKEN)


@pytest.fixture
def corrupt_browsers(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    class Broken:
        def joinpath(self, _: str) -> Broken:
            return self

        def read_text(self, encoding: str = "") -> str:
            return "{not json"

    monkeypatch.setattr(browsers_mod, "files", lambda _: Broken())
    browsers_mod.browsers.cache_clear()
    yield
    browsers_mod.browsers.cache_clear()


def test_corrupt_browser_data_fails_at_start_with_exit_10(corrupt_browsers: None) -> None:
    got = build_session(
        target=NOTES, self_bundle_ids=frozenset(), emit=print, stop=StopSwitch(), tickets=None
    )
    assert not isinstance(got, session_mod.Session)
    assert (got.code, got.stderr) == (10, text.RULES_BROKEN)


def test_session_builds_with_the_shipped_rules() -> None:
    got = build_session(
        target=NOTES, self_bundle_ids=frozenset(), emit=print, stop=StopSwitch(), tickets=None
    )
    assert isinstance(got, session_mod.Session)
