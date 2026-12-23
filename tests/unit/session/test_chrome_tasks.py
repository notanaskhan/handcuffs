"""chrome-task: the product-mode success test's task #1, offline, through the real Session, Gate, Dispatcher,
tickets and ActSender with a fake Chrome client (chrome_support) and a scripted planner (Turns).

"open youtube in a new tab" and "search YouTube for lo-fi music and play the first result" both reach `done`
in Chrome with the lines a planner following the browser rules in hc.prompts.planner writes."""

from typing import Any

import pytest

from hc.app.result import classify
from hc.observe.table import ElementTable
from hc.prompts.planner import build_planner_prompt
from hc.session import run_text as text
from unit.app.test_progress_live import live_feed
from unit.session.chrome_support import (
    ADDRESS,
    CHROME,
    FIRST_RESULT,
    NEW_TAB,
    YT_SEARCH,
    YT_SEARCH_BUTTON,
    chrome_screen,
)
from unit.session.step_support import LiveRun, Turns, live_rig, play

pytestmark = pytest.mark.asyncio


def screens(run: LiveRun, after_acts: list[tuple[int, str, str | None, str | None]]) -> None:
    """The fake Chrome's screen follows the acts sent so far: (acts, page, focus, typed), last match wins."""

    def change(_index: int, body: Any) -> Any:
        page, focus, typed = after_acts[0][1:]
        for acts, p, f, t in after_acts:
            if run.link.acts >= acts:
                page, focus, typed = p, f, t
        return chrome_screen(page, focus=focus, gen=body.gen, typed=typed).body

    run.link.change = change


def acts(run: LiveRun) -> list[tuple[str, Any]]:
    return [(a.body.args.op, a.body.target.ref if a.body.target else None) for a in run.link.act_messages()]


def ends(run: LiveRun) -> list[dict[str, Any]]:
    return [r for r in run.records() if r.get("event") == "task_end"]


async def test_open_youtube_in_a_new_tab_reaches_done() -> None:
    run = live_rig(target=CHROME, reply=chrome_screen("blank"))
    screens(run, [(0, "blank", None, None), (1, "new_tab", ADDRESS, None),
                  (2, "new_tab", ADDRESS, "youtube.com"), (3, "youtube", None, None)])  # fmt: skip
    planner = Turns(
        ["keys cmd+t", "look"],  # a new tab changes the screen: look before typing (no stale, no re-plan)
        [f'put {ADDRESS} "youtube.com" replace', "keys return", "look"],
        ['done "Opened YouTube in a new tab"'],
    )
    got = await play(run, planner, loop=True, task="open youtube in a new tab")
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert run.denied_rules() == []
    assert acts(run) == [("keys", None), ("set", ADDRESS), ("keys", None)]
    [end] = ends(run)
    assert end["end"] == "done", end


async def test_search_youtube_for_lofi_and_play_the_first_result_reaches_done() -> None:
    run = live_rig(target=CHROME, reply=chrome_screen("youtube"))
    screens(run, [(0, "youtube", None, None), (1, "youtube", YT_SEARCH, None), (2, "results", None, None)])
    planner = Turns(
        [f'put {YT_SEARCH} "lo-fi music" replace', f"tap {YT_SEARCH_BUTTON}", "look"],
        [f"tap {FIRST_RESULT}", 'done "Playing lofi hip hop radio"'],
    )
    got = await play(run, planner, loop=True, task="search YouTube for lo-fi music and play the first result")
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert run.denied_rules() == []
    assert acts(run) == [("set", YT_SEARCH), ("press", YT_SEARCH_BUTTON), ("press", FIRST_RESULT)]
    [end] = ends(run)
    assert end["end"] == "done", end


async def test_search_youtube_with_return_then_open_the_first_result_reaches_done() -> None:
    """return-smart (human 2026-12-23, ADR 0072): Return in YouTube's search box (a web combo box that
    autocompletes) just runs with no card; the planner looks and opens the first result (closed loop)."""
    run = live_rig(target=CHROME, reply=chrome_screen("youtube"))
    screens(run, [(0, "youtube", None, None), (1, "youtube", YT_SEARCH, None), (2, "results", None, None)])
    planner = Turns(
        [f'put {YT_SEARCH} "lo-fi music" replace', "keys return", "look"],
        [f"tap {FIRST_RESULT}", 'done "Playing lofi hip hop radio"'],
    )
    got = await play(run, planner, loop=True, task="search YouTube for lo-fi music and play the first result")
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert run.denied_rules() == []
    assert acts(run) == [("set", YT_SEARCH), ("keys", None), ("press", FIRST_RESULT)]
    [end] = ends(run)
    assert end["end"] == "done", end


async def test_an_ask_with_no_answer_channel_ends_with_the_question_not_planner_failed() -> None:
    """The live evidence: Chrome in front, "open youtube in a new tab", the planner asked. The app tree has no
    answer channel, so the task pauses (exit 11); the result is cancelled / needs_answer with the question."""
    run = live_rig(target=CHROME, reply=chrome_screen("blank"))
    planner = Turns(['ask "Which YouTube page should I open?"'])
    got = await play(run, planner, loop=True, task="open youtube in a new tab")
    assert got.code == text.EXIT_TURN
    feed, sent = live_feed()
    for line in run.printed:
        feed(line)
    assert [p.kind for p in sent] == []  # no "Asking you before: ask you something"
    assert classify("turn", got.code, feed.counts, None) == ("cancelled", "needs_answer")
    assert feed.counts.question == "Which YouTube page should I open?"


async def test_the_browser_essentials_survive_prompt_trimming() -> None:
    """Page content first in walk order (as a web-heavy walk gives it) and a tight budget: the address bar,
    tabs, new tab and back / forward are still in the planner's SCREEN."""
    body = chrome_screen("results").body
    web_first = [e for e in body.elements if e.in_web] + [e for e in body.elements if not e.in_web]
    table = ElementTable.from_observation(body.model_copy(update={"elements": web_first}))
    prompt = build_planner_prompt(task="play lo-fi", table=table, tag="0123abcd4567", budget_tokens=4000)
    assert prompt.trimmed_rows > 100
    for ref in ("e1", "e2", "e20", "e21", NEW_TAB, ADDRESS, YT_SEARCH, FIRST_RESULT):
        assert ref in prompt.shown_refs, ref


async def test_one_reply_with_many_lines_keeps_the_stale_check() -> None:
    """speed (ADR 0069): the prompt now asks for every sure line in one reply. The gate is unchanged: a
    new tab is a structural change, so the put after it in the same reply is refused `deny.plan_stale`
    before the gate and the run re-plans from a fresh look."""
    run = live_rig(target=CHROME, reply=chrome_screen("blank"))
    screens(run, [(0, "blank", None, None), (1, "new_tab", ADDRESS, None),
                  (2, "new_tab", ADDRESS, "youtube.com"), (3, "youtube", None, None)])  # fmt: skip
    planner = Turns(
        ["keys cmd+t", f'put {ADDRESS} "youtube.com" replace', "keys return", 'done "Opened YouTube"'],
        [f'put {ADDRESS} "youtube.com" replace', "keys return", 'done "Opened YouTube"'],
    )
    got = await play(run, planner, loop=True, task="open youtube in a new tab")
    assert run.denied_rules() == ["deny.plan_stale"]
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert acts(run) == [("keys", None), ("set", ADDRESS), ("keys", None)]
    [end] = ends(run)
    assert end["end"] == "done", end


async def test_typing_return_and_done_need_one_model_call() -> None:
    """speed (ADR 0069): with the address bar on SCREEN, put + Return + done is one reply and one model call:
    no look in between, no denial, and the turn ends done."""
    run = live_rig(target=CHROME, reply=chrome_screen("new_tab", focus=ADDRESS))
    screens(run, [(0, "new_tab", ADDRESS, None), (1, "new_tab", ADDRESS, "youtube.com"),
                  (2, "youtube", None, None)])  # fmt: skip
    planner = Turns([f'put {ADDRESS} "youtube.com" replace', "keys return", 'done "Opened YouTube"'])
    got = await play(run, planner, loop=True, task="open youtube")
    assert got.code == text.EXIT_OK, (got.err, run.denied_rules())
    assert run.denied_rules() == []
    assert acts(run) == [("set", ADDRESS), ("keys", None)]
    [end] = ends(run)
    assert end["end"] == "done", end
