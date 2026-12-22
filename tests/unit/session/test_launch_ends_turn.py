"""F192 D9 (Rev 1 R2, R3, R6) and features.json step 3: a launch ends the task. Lines after it never run (a
fixed count line); a denied launch prints one fixed line by precedence; the ambiguity question is built from
the catalog, never from the planner; a declined launch card never re-plans."""

from typing import Any

import pytest

from guardrails.action_path_drivers import NO, Case
from hc.safety.gate import Mode
from hc.session import run_text as text
from hc.session.step_end import denied_line
from unit.session.launch_session_support import (
    CANARY,
    CHROME,
    NOTES_APP,
    TERMINAL,
    entry,
    listed,
    run,
    session_with,
)
from unit.session.live_confirm_support import Rec

# ADR 0066: the relaxed classes (delete, quit, high-risk apps) are the asking action here: [asks] on.
pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("no_lost_tasks"), pytest.mark.asks_on]
TAG = "[cli · Notes]"
COLD_CHROME = entry("com.google.Chrome", "Google Chrome")  # F193: not running, so Rehearsal stops (D1)


def acts(link: Any) -> int:
    return sum(1 for m in link.sent if getattr(m, "type", None) == "act")


async def test_ambiguous_question_from_the_catalog() -> None:  # M5, M24
    spy = await listed(CHROME, CANARY, NOTES_APP)
    session = session_with(spy)
    planner_text = 'launch "Google Chrome"\nsay "pick com.evil.app please"'
    got = await run(session, planner_text)
    question = (f'{TAG} Which app did you mean: "Google Chrome" (com.google.Chrome), "Google Chrome" '
                "(com.google.Chrome.canary)?")  # fmt: skip
    assert question in got.out
    assert [r["rule_ids"] for r in got.events if r.get("verb") == "launch"] == [["launch.ambiguous"]]
    assert acts(got.link) == 0 and got.code == text.EXIT_OK
    assert "com.evil.app" not in "\n".join(got.out + got.err)  # the planner's text never reaches the question
    assert all("com.google.Chrome.canary" not in line for line in got.out if line.startswith("{"))


async def test_question_caps_at_five() -> None:
    rows = [entry(f"com.example{i}.ledger", "Ledger") for i in (6, 2, 4, 1, 3, 7, 5)]
    spy = await listed(*rows, NOTES_APP)
    got = await run(session_with(spy), 'launch "Ledger"')
    (line,) = [x for x in got.out if "Which app" in x]
    shown = ", ".join(f'"Ledger" (com.example{i}.ledger)' for i in range(1, 6))
    assert line == f"{TAG} Which app did you mean: {shown}, and 2 more?"


async def test_question_escapes_names() -> None:
    long = "N" * 60
    spy = await listed(entry("com.a.one", 'Say "hi"'), entry("com.b.one", 'Say "hi"'),
                       entry("com.c.x", long), entry("com.d.x", long), NOTES_APP)  # fmt: skip
    got = await run(session_with(spy), 'launch "Say \\"hi\\""')
    (line,) = [x for x in got.out if "Which app" in x]
    assert line == f'{TAG} Which app did you mean: "Say \\"hi\\"" (com.a.one), "Say \\"hi\\"" (com.b.one)?'
    got = await run(session_with(await listed(entry("com.c.x", long), entry("com.d.x", long), NOTES_APP)),
                    f'launch "{long}"')  # fmt: skip
    (line,) = [x for x in got.out if "Which app" in x]
    assert f'"{"N" * 39}…" (com.c.x)' in line


async def test_nameless_candidate_shows_its_id() -> None:
    spy = await listed(entry("com.a.ledger", None), entry("com.b.ledger", "Ledger"), NOTES_APP)
    got = await run(session_with(spy), 'launch "ledger"')
    assert f'{TAG} Which app did you mean: com.a.ledger, "Ledger" (com.b.ledger)?' in got.out


async def test_truncated_catalog_asks_with_the_tail() -> None:  # R2
    from unit.session.apps_support import answer, ids, rig
    from unit.session.launch_session_support import Spy

    r = rig()
    await r.apps.start()
    r.apps.deliver(answer(ids(r)[0], CHROME, NOTES_APP, truncated=True))
    session = session_with(Spy(r))
    got = await run(session, 'launch "Google Chrome"')
    assert (f"{TAG} Which app did you mean: \"Google Chrome\" (com.google.Chrome), or an app that isn't "
            "listed "
            "(say its bundle id)?") in got.out  # fmt: skip


@pytest.mark.parametrize("variant", ["allow", "deny", "rehearsal-allow"])
async def test_lines_after_a_launch_are_dropped(variant: str, monkeypatch: pytest.MonkeyPatch) -> None:  # M23
    name = "Frobnicator" if variant == "deny" else "chrome"
    script = f'launch "{name}"\nput e3 "hi"\ntap e8'
    spy = await listed(CHROME if variant == "allow" else COLD_CHROME, NOTES_APP)  # F193: a cold app ends it
    if variant == "allow":  # armed Live: the act is built and recorded (the rig has no sender)
        rec = Rec(monkeypatch, Case("launch", (script,), 1, wired=True))
        spy.install(rec.r.session)
        got = await run(rec.r.session, script, confirm=rec.confirm, link=rec.link)
        assert [a.verb.value for _, a, _ in rec.r.log.submits] == ["launch"]
        assert len(rec.r.log.built) == 1
    else:
        session = session_with(spy)
        got = await run(session, script)
        assert session.ctx.mode is Mode.REHEARSAL
    if variant != "allow":  # Live `ready` prints no record (the rig's submits are checked above)
        gated = [r["verb"] for r in got.events if r.get("verb") in ("launch", "put", "tap")]
        assert gated == ["launch"]  # the put and the tap are never gated
    assert f"{TAG} 2 line(s) after the launch were not run" in got.out
    assert got.code == text.EXIT_OK and acts(got.link) == 0
    if variant == "deny":
        assert f'{TAG} No app called "Frobnicator" is installed' in got.out
    if variant == "rehearsal-allow":
        assert any('open "Google Chrome" (com.google.Chrome)' in x and "(would do)" in x for x in got.out)


async def test_a_launch_alone_prints_no_count_line() -> None:
    got = await run(session_with(await listed(COLD_CHROME, NOTES_APP)), 'launch "chrome"')
    assert not any("after the launch" in x for x in got.out) and got.code == text.EXIT_OK


async def test_declined_launch_card_drops_the_turn(monkeypatch: pytest.MonkeyPatch) -> None:  # M34
    rec = Rec(monkeypatch, Case("launch", ('launch "Terminal"',), 0, answers=(NO,), wired=True))
    (await listed(CHROME, TERMINAL, NOTES_APP)).install(rec.r.session)
    got = await rec.play('launch "Terminal"', then=('launch "Terminal"',))
    assert len(got.provider.requests) == 1  # never re-planned
    assert rec.r.log.built == [] and rec.r.log.minted == [] and acts(got.link) == 0
    assert any(line.endswith("the rest of this task was dropped.") for line in got.out)
    assert not any("retrying" in line for line in got.err)


PRECEDENCE = [
    (("deny.private_mode", "launch.unknown"), f"{TAG} {text.LAUNCH_PRIVATE}"),
    (("launch.unknown", "deny.private_mode"), f"{TAG} {text.LAUNCH_PRIVATE}"),
    (("deny.claim", "launch.lookalike"), f"{TAG} {text.LAUNCH_CLAIM}"),
    (("launch.lookalike", "deny.claim"), f"{TAG} {text.LAUNCH_CLAIM}"),
    (("deny.self", "deny.private_mode"), f"{TAG} {text.LAUNCH_NEVER}"),
    (("deny.private_mode", "deny.system_security"), f"{TAG} {text.LAUNCH_NEVER}"),
    (
        ("launch.unknown", "launch.lookalike"),
        f'{TAG} "Zed" looks like another app\'s name, so nothing was opened',
    ),
    (("launch.unknown", "launch.ambiguous"), "QUESTION"),
    (("launch.unknown",), f'{TAG} No app called "Zed" is installed'),
    (("label.reads",), None),
]


@pytest.mark.parametrize(("rules", "line"), PRECEDENCE)
async def test_denied_line_precedence(rules: tuple[str, ...], line: str | None) -> None:  # M35
    assert denied_line(TAG, rules, "Zed", lambda: "QUESTION") == line
