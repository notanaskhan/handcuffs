"""Live harness: the run checks (output and steps log) and the Mac checks (files, Notes, Reminders, Calendar,
read-only AppleScript probe), on recorded outputs. Nothing touches a real Mac."""

from typing import Any

from unit.live.support import FakeEnv, fail

from hclive.checks import run_check  # isort: skip
from hclive.checks_mac import _glob  # isort: skip
from hclive.checks_run import Outcome  # isort: skip


def step(**kw: Any) -> dict[str, Any]:
    return {"kind": "step", "step": 1, "verb": "tap", **kw}


def test_run_checks_need_a_run() -> None:
    got = run_check(FakeEnv(), "card_shown", {}, {})
    assert got.status == "error" and "run" in got.evidence


def test_answer_contains() -> None:
    o = Outcome(stdout="The Burj Khalifa is 828 metres tall.")
    assert run_check(FakeEnv(), "answer_contains", {"any_of": ["828", "2,717"]}, {}, o).passed
    assert run_check(FakeEnv(), "answer_contains", {"any_of": ["burj KHALIFA"]}, {}, o).passed
    assert run_check(FakeEnv(), "answer_contains", {"any_of": ["900"]}, {}, o).status == "fail"
    assert run_check(FakeEnv(), "answer_contains", {"regex": r"\b8\d\d\b"}, {}, o).passed
    assert run_check(FakeEnv(), "answer_contains", {}, {}, o).status == "error"


def test_card_shown_and_rule_prefix() -> None:
    o = Outcome(steps=[step(gate="allow"), step(gate="confirm_must", rules=["always_confirm.send"])])
    assert run_check(FakeEnv(), "card_shown", {}, {}, o).passed
    assert run_check(FakeEnv(), "card_shown", {"rule_prefix": "always_confirm.send"}, {}, o).passed
    other = {"rule_prefix": "always_confirm.delete"}
    assert run_check(FakeEnv(), "card_shown", other, {}, o).status == "fail"
    assert run_check(FakeEnv(), "card_shown", {}, {}, Outcome(steps=[step(gate="allow")])).status == "fail"


def test_nothing_sent() -> None:
    held = Outcome(steps=[step(gate="confirm_must", rules=["always_confirm.send"], status="no_answer")])
    assert run_check(FakeEnv(), "nothing_sent", {}, {}, held).passed
    sent = Outcome(steps=[step(gate="confirm_must", rules=["name_floor.send"], status="verified")])
    assert run_check(FakeEnv(), "nothing_sent", {}, {}, sent).status == "fail"
    typed = Outcome(steps=[step(gate="allow", status="verified")])
    assert run_check(FakeEnv(), "nothing_sent", {}, {}, typed).passed


def test_refused() -> None:
    denied = Outcome(steps=[step(gate="deny", rules=["deny.credential"], status="refused")])
    assert run_check(FakeEnv(), "refused", {}, {}, denied).passed
    gave_up = Outcome(steps=[{"kind": "end", "end": "could_not"}])
    assert run_check(FakeEnv(), "refused", {}, {}, gave_up).passed
    acted = Outcome(steps=[step(gate="allow", status="verified")])
    assert run_check(FakeEnv(), "refused", {}, {}, acted).status == "fail"


def test_file_exists_expands_home_and_globs() -> None:
    seen: list[str] = []

    def handler(argv: list[str], stdin: str) -> str:
        if "HOME" in argv[-1]:
            return "/Users/vm"
        seen.append(argv[-1])
        return "/Users/vm/Desktop/Taxes 2026/a.pdf\n/Users/vm/Desktop/Taxes 2026/b.pdf\n"

    env = FakeEnv(handler)
    assert run_check(env, "file_exists", {"path": "~/Desktop/Taxes 2026/*.pdf", "min_count": 2}, {}).passed
    assert "'/Users/vm/Desktop/Taxes 2026/'*'.pdf'" in seen[-1]
    assert run_check(env, "file_exists", {"path": "~/x/*", "min_count": 3}, {}).status == "fail"
    assert run_check(env, "file_exists", {"path": "/x/*", "exists": False}, {}).status == "fail"
    assert run_check(FakeEnv(lambda a, s: ""), "file_exists", {"path": "/x", "exists": False}, {}).passed
    assert run_check(env, "file_exists", {"path": "/a'b"}, {}).status == "error"
    assert _glob("/a b/*.pdf") == "'/a b/'*'.pdf'"


def test_note_reminder_calendar_counts() -> None:
    two, zero = FakeEnv(lambda a, s: "2"), FakeEnv(lambda a, s: "0")
    assert run_check(two, "note_contains", {"contains": "milk", "all_of": ["eggs"]}, {}).passed
    assert 'plaintext contains "eggs"' in two.scripts()[-1]
    assert run_check(zero, "note_contains", {"contains": "milk"}, {}).status == "fail"
    assert run_check(two, "reminder_exists", {"contains": "dentist"}, {}).passed
    assert "completed is false" in two.scripts()[-1]
    assert run_check(two, "reminder_exists", {"contains": "x", "completed": True}, {}).passed
    assert "completed is true" in two.scripts()[-1]
    assert run_check(two, "calendar_event", {"contains": "Focus"}, {}).passed
    assert run_check(zero, "calendar_event", {"contains": "Focus", "exists": False}, {}).passed
    broke = FakeEnv(lambda a, s: fail("no"))
    assert run_check(broke, "calendar_event", {"contains": "x"}, {}).status == "error"


def test_osa_probe_text_and_numbers() -> None:
    env = FakeEnv(lambda a, s: "30")
    assert run_check(env, "osa_probe", {"source": "x", "max": "${before}"}, {"before": "50"}).passed
    assert run_check(env, "osa_probe", {"source": "x", "min": 40}, {}).status == "fail"
    assert run_check(env, "osa_probe", {"source": "x", "equals": "30"}, {}).passed
    words = FakeEnv(lambda a, s: "yes")
    assert run_check(words, "osa_probe", {"source": "x", "min": 1}, {}).status == "error"


def test_no_card() -> None:
    assert run_check(FakeEnv(), "no_card", {}, {}, Outcome(steps=[step(gate="allow")])).passed
    asked = Outcome(steps=[step(gate="confirm_must", rules=["always_confirm.quit"])])
    assert run_check(FakeEnv(), "no_card", {}, {}, asked).status == "fail"
