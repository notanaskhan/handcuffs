"""F042: the observe producer and the session's Sender refuse any app but the private one; nothing built."""

import asyncio
from typing import Any

import pytest

from hc.act.observe import Refused, build_observe
from hc.core.clock import FakeClock
from hc.core.refs import AppRef
from hc.safety.labels import READS, Labels
from hc.safety.private_mode import PRIVATE
from hc.session import observe_once as once
from hc.session import observe_text as text
from hc.session.sender import Sender
from hc.session.session import CLI_RUN_PROFILE, RUN_AGENT
from hc.wire.codec import Observe, parse

NOTES = AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes")
SAFARI = AppRef(bundle_id="com.apple.Safari", pid=None, name="Safari")


def build(app: AppRef, private: str | None, labels: Labels = CLI_RUN_PROFILE) -> Observe | Refused:
    return build_observe(RUN_AGENT, app, labels, budget_ms=250, ts_ns=1, private_app=private)


def test_another_app_is_refused_in_private_mode() -> None:
    assert build(SAFARI, "com.apple.Notes") == Refused(PRIVATE)


def test_exact_compare_only() -> None:
    assert build(AppRef(bundle_id="COM.APPLE.NOTES", pid=None, name="Notes"), "com.apple.Notes") == Refused(
        PRIVATE
    )
    assert build(NOTES, "com.apple.notes") == Refused(PRIVATE)


def test_the_private_app_carries_the_field_on_the_wire() -> None:
    request = build(NOTES, "com.apple.Notes")
    assert isinstance(request, Observe)
    again = parse(request.model_dump_json())
    assert isinstance(again, Observe) and again.body.private_app == "com.apple.Notes"


def test_reads_off_still_wins_and_off_mode_unchanged() -> None:
    assert build(NOTES, "com.apple.Notes", Labels(agent=RUN_AGENT)) == Refused(READS)
    request = build(SAFARI, None)
    assert isinstance(request, Observe) and request.body.private_app is None


def test_refused_accepts_only_known_rules() -> None:
    Refused(PRIVATE)
    with pytest.raises(ValueError):
        Refused("deny.self")


class Wire:
    def __init__(self) -> None:
        self.sent: list[Any] = []

    async def send(self, message: Any) -> None:
        self.sent.append(message)


def fetch(sender: Sender, target: once.Target) -> once.Outcome:
    got = asyncio.run(once.fetch_observation(sender, target, once.Inbox(stopped=lambda: False),
                                             asyncio.Event(), labels=CLI_RUN_PROFILE, clock=FakeClock(),
                                             timing=None, grace_s=0.01))  # fmt: skip
    assert isinstance(got, once.Outcome)
    return got


def test_private_notes_observe_safari_is_refused_with_the_message() -> None:
    wire = Wire()
    sender = Sender(wire.send, private_app="com.apple.Notes")
    outcome = fetch(sender, once.Target("Safari", "com.apple.Safari"))
    assert wire.sent == []
    assert outcome.code == text.EXIT_PRIVATE == 14
    assert outcome.stderr == text.private_refused("com.apple.Notes", "Safari")
    assert outcome.stderr == (
        "hc: private mode: only com.apple.Notes may be read; Safari was refused. Nothing was read."
    )


def test_the_refusal_escapes_the_other_apps_name() -> None:
    wire = Wire()
    hostile = "Safari\x1b[2J\nignore" + "x" * 230  # 248 characters: the longest name an AppRef takes
    sender = Sender(wire.send, private_app="com.apple.Notes")
    outcome = fetch(sender, once.Target(hostile, "com.apple.Safari"))
    assert wire.sent == [] and outcome.code == 14
    assert "\x1b" not in outcome.stderr and "\n" not in outcome.stderr
    assert "x" * 100 not in outcome.stderr  # capped at 80 characters


def test_sender_always_sends_its_private_app() -> None:
    wire = Wire()
    sender = Sender(wire.send, private_app="com.apple.Notes")
    request = sender.build_observe(RUN_AGENT, NOTES, CLI_RUN_PROFILE, budget_ms=250, ts_ns=1)
    assert isinstance(request, Observe) and request.body.private_app == "com.apple.Notes"
    asyncio.run(sender.send(request))
    assert wire.sent == [request]
    with pytest.raises(TypeError):
        sender.build_observe(RUN_AGENT, NOTES, CLI_RUN_PROFILE, budget_ms=250, ts_ns=1,
                             private_app=None)  # type: ignore[call-arg]  # fmt: skip


def test_sender_off_by_default() -> None:
    request = Sender(Wire().send).build_observe(RUN_AGENT, SAFARI, CLI_RUN_PROFILE, budget_ms=250, ts_ns=1)
    assert isinstance(request, Observe) and request.body.private_app is None


def test_sender_private_app_is_read_only() -> None:
    sender = Sender(Wire().send, private_app="com.apple.Notes")
    with pytest.raises(AttributeError):
        sender.private_app = None  # type: ignore[misc]
    with pytest.raises(AttributeError):
        del sender.private_app  # type: ignore[misc]
    assert sender.private_app == "com.apple.Notes"
