"""F179 (b): the gate's language is the target app's own, from each observation; never the Mac's."""

import dataclasses
import json
from typing import Any

import pytest

from hc.cli import host
from hc.cli.run_cmd import RunConfig
from hc.core.language import app_language
from hc.core.refs import AppRef
from hc.safety.gate import GateDecision
from hc.session import run_text as text
from hc.session.session import Session
from hc.session.stop import StopSwitch
from unit.session.run_support import NOTES, element, lines, new_session, observation, turn

OK_BUTTON = [element("e3", "AXButton", "OK")]
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=None, name="Safari")


def rules(session: Session) -> list[list[str]]:
    printed: list[str] = session.printed  # type: ignore[attr-defined]
    return [json.loads(line)["rule_ids"] for line in printed if line.startswith("{")]


NON_ENGLISH_NOTE = "note:always_confirm.non_english_ui"  # F187 (ADR 0055, L25): a note, no longer a card


def spy(session: Session) -> list[GateDecision]:
    """Every decision the session's gate makes (the printed record carries rule ids, not notes)."""
    seen: list[GateDecision] = []
    real = session.gate.decide

    async def decide(action: Any, ctx: Any) -> GateDecision:
        decision = await real(action, ctx)
        seen.append(decision)
        return decision

    session.gate.decide = decide  # type: ignore[method-assign]
    return seen


@pytest.mark.asyncio
async def test_the_apps_language_reaches_the_gate_not_the_macs() -> None:
    session = new_session(language=None)
    seen = spy(session)
    run = await turn(
        lines("tap e3"), session=session, reply=observation(elements=OK_BUTTON, app_language="de")
    )
    assert session.ctx.ui_language == "de"
    assert NON_ENGLISH_NOTE in seen[0].reasons  # an English word, in a German app
    assert not any(text.language_unknown("Notes") in line for line in run.out)


@pytest.mark.asyncio
async def test_an_english_app_presses_plainly() -> None:
    session = new_session(language=None)
    seen = spy(session)
    await turn(lines("tap e3"), session=session, reply=observation(elements=OK_BUTTON, app_language="en-GB"))
    assert session.ctx.ui_language == "en-GB"
    assert "always_confirm.non_english_ui" not in rules(session)[0]
    assert NON_ENGLISH_NOTE not in seen[0].reasons


@pytest.mark.parametrize("value", [None, "", "  ", "Base", "base", "deé", "x" * 36, "en-", "e"])
@pytest.mark.asyncio
async def test_unknown_or_malformed_is_non_english(value: Any) -> None:
    session = new_session(language="en")  # the constructor's test seam is overridden by the observation
    seen = spy(session)
    run = await turn(
        lines("tap e3"), session=session, reply=observation(elements=OK_BUTTON, app_language=value)
    )
    assert session.ctx.ui_language is None
    assert NON_ENGLISH_NOTE in seen[0].reasons
    assert sum(text.language_unknown("Notes") in line for line in run.out) == 1


@pytest.mark.parametrize("value", [42, ["de"], {"de": 1}, b"de"])
def test_app_language_refuses_other_types(value: object) -> None:
    assert app_language(value) is None


@pytest.mark.parametrize("value", ["de", "en", "en-GB", "en_US", "zh-Hant-TW", "pt-BR", "x" * 8])
def test_app_language_accepts_codes(value: str) -> None:
    assert app_language(value) == value


@pytest.mark.asyncio
async def test_a_browser_target_stays_none_whatever_the_client_says() -> None:
    session = new_session(target=SAFARI, language=None)
    safari = {"bundle_id": "com.apple.Safari", "name": "Safari", "pid": 4242}
    await turn(
        lines("tap e3"), session=session, reply=observation(elements=OK_BUTTON, app_language="en", app=safari)
    )
    assert session.ctx.ui_language is None


def test_before_the_first_observation_the_language_is_unknown() -> None:
    session = Session(target=NOTES, self_bundle_ids=frozenset(), emit=lambda _: None, stop=StopSwitch())
    assert session.ctx.ui_language is None


def test_the_macs_preferences_are_no_source_any_more() -> None:
    assert not hasattr(host, "ui_language")
    assert "language" not in {f.name for f in dataclasses.fields(RunConfig)}
