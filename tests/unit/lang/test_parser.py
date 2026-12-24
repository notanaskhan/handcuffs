"""F010: command language parser (docs/sprints/F010.md)."""

import random
import unicodedata
from pathlib import Path

import pytest

from hc.core.action import Verb
from hc.lang.parser import Command, ParseError, parse_line

ROOT = Path(__file__).parents[3]


def plan_examples() -> list[str]:
    plan = (ROOT / "docs/plan.md").read_text(encoding="utf-8")
    block = plan.split("### 4.2 Command language", 1)[1].split("```", 2)[1]
    return [line for line in block.splitlines() if line.strip()]


EXPECTED = {
    "tap": (Verb.TAP, "e12", {}),
    "put": (Verb.PUT, "e7", {"text": "bread", "at": "end"}),
    "keys": (Verb.KEYS, None, {"combo": "cmd+shift+n"}),
    "scroll": (Verb.SCROLL, "e3", {"direction": "down", "amount": 3}),
    "pick": (Verb.PICK, "e9", {"item": "Large"}),
    "find": (Verb.FIND, None, {"text": "Invoices 2026"}),
    "launch": (Verb.LAUNCH, None, {"app": "Safari"}),
    "wait": (Verb.WAIT, None, {"ms": 300}),
    "look": (Verb.LOOK, None, {}),
    "ask": (Verb.ASK, None, {"text": "Which Sam — Sam Lee or Sam Ortiz?"}),
    "say": (Verb.SAY, None, {"text": "Added bread."}),
    "done": (Verb.DONE, None, {"text": "Added bread to Shopping"}),
    "fail": (Verb.FAIL, None, {"text": "The note is locked"}),
}


def ok(text: str, line_no: int = 1) -> Command:
    result = parse_line(text, line_no)
    assert isinstance(result, Command), result
    return result


def err(text: str, line_no: int = 1) -> ParseError:
    result = parse_line(text, line_no)
    assert isinstance(result, ParseError), result
    return result


@pytest.mark.parametrize("line", plan_examples())
def test_every_plan_example_parses(line: str) -> None:
    cmd = ok(line, 7)
    verb, target, args = EXPECTED[line.split()[0]]
    assert (cmd.verb, cmd.target, dict(cmd.args), cmd.line_no) == (verb, target, args, 7)


def test_plan_examples_cover_every_verb() -> None:
    runtime_only = {"bring_forward", "file", "integration"}  # F053, ADR 0079, 0085: never a planner line
    assert {line.split()[0] for line in plan_examples()} == {v.value for v in Verb} - runtime_only


@pytest.mark.parametrize(
    ("line", "text"),
    [
        ('put e7 "a\\nb"', "a\nb"),
        ('put e7 "say \\"hi\\""', 'say "hi"'),
        ('put e7 "a\\\\b"', "a\\b"),
        ('put e7 "a # not a comment"', "a # not a comment"),
        ('put e7 "café 🙂"', "café 🙂"),
    ],
)
def test_put_strings_and_escapes(line: str, text: str) -> None:
    assert ok(line).args["text"] == text


@pytest.mark.parametrize(
    ("line", "at"),
    [('put e7 "x"', "end"), ('put e7 "x" at start', "start"), ('put e7 "x" at selection', "selection"),
     ('put e7 "x" replace', "replace")],
)  # fmt: skip
def test_put_positions(line: str, at: str) -> None:
    assert ok(line).args["at"] == at


def test_unknown_verb_is_parse_error_with_line_number() -> None:
    e = err("click e1", 12)
    assert e.line_no == 12
    assert "unknown verb" in e.message


def test_wait_and_scroll_are_clamped_with_warnings() -> None:
    wait = ok("wait 99999")
    assert wait.args["ms"] == 2000 and wait.warnings
    scroll = ok("scroll e3 down 99")
    assert scroll.args["amount"] == 50 and scroll.warnings
    assert ok("scroll window up").target is None and ok("scroll window up").args["amount"] == 1


@pytest.mark.parametrize("line", ["", "   ", "# just a comment", "\t# x"])
def test_blank_and_comment_lines_are_none(line: str) -> None:
    assert parse_line(line, 1) is None


def test_trailing_comment_is_ignored() -> None:
    assert ok("tap e1   # press it").target == "e1"


@pytest.mark.parametrize(
    "line",
    [
        'put e7 "unterminated',
        'put e7 "bad \\t escape"',
        "tap x1",
        "tap",
        "tap e1 e2",
        "put e7",
        'put e7 "a\\nb" replace',
        'put e7 "x" at middle',
        "wait -1",
        "wait soon",
        "scroll e3 sideways",
        "scroll e3 down 0",
        "keys cmd shift",
        "keys CMD+N",
        'say "' + "x" * 2001 + '"',
        'find "' + "x" * 201 + '"',
        'launch "' + "x" * 256 + '"',
        'say "tab\there"',
        "Tap e1",
        "look now",
        'say "x" "y"',
        "tap e1234567",
    ],
)
def test_bad_lines_are_parse_errors(line: str) -> None:
    e = err(line, 3)
    assert e.line_no == 3 and e.message
    assert len(e.excerpt) <= 80


def test_parse_error_excerpt_is_short_for_huge_lines() -> None:
    assert len(err("x" * 100_000).excerpt) <= 80


def _random_line(rng: random.Random) -> str:
    alphabet = ['"', "\\", "n", " ", "e", "1", "#", "\t", "\x00", "🙂", "\u2028", "at", "end", "x",
                "\x9b", "\x85", "\u202e", "\r", "9" * 12, "\ud800", "\u200d"]  # fmt: skip
    words = [rng.choice([v.value for v in Verb] + ["click", "", "e9", "window", "replace"])]
    words += [
        "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 12))) for _ in range(rng.randint(0, 5))
    ]
    return " ".join(words)


def test_fuzz_random_lines_never_raise() -> None:
    rng = random.Random(1234)
    for i in range(5000):
        result = parse_line(_random_line(rng), i + 1)
        assert result is None or isinstance(result, Command | ParseError)


def test_fuzz_mutated_examples_never_raise() -> None:
    rng = random.Random(99)
    examples = plan_examples()
    for i in range(2000):
        line = list(rng.choice(examples))
        for _ in range(rng.randint(1, 4)):
            pos = rng.randrange(len(line) + 1)
            line.insert(pos, rng.choice(['"', "\\", " ", "x", "\n", "#"]))
        result = parse_line("".join(line), i + 1)
        assert result is None or isinstance(result, Command | ParseError)


def test_non_string_input_is_a_parse_error_not_an_exception() -> None:
    assert isinstance(parse_line(None, 1), ParseError)  # type: ignore[arg-type]


# --- rev 2 ---------------------------------------------------------------------------------------------


HUGE = "9" * 10_000


@pytest.mark.parametrize(("line", "key", "value"), [("wait " + HUGE, "ms", 2000),
                                                     ("scroll e3 down " + HUGE, "amount", 50)])  # fmt: skip
def test_huge_numbers_clamp_without_reaching_int(line: str, key: str, value: int) -> None:
    cmd = ok(line)
    assert cmd.args[key] == value and cmd.warnings


@pytest.mark.parametrize(
    "line",
    ["wait -" + HUGE, "wait \u0663\u0660\u0660", "wait ²", "tap e\u0661", "tap e1\n", "scroll e3 down ³"],
)
def test_non_ascii_digits_and_negatives_are_parse_errors(line: str) -> None:
    err(line)


def test_comment_leaves_no_trace() -> None:
    assert ok("tap e12 # harmless") == ok("tap e12")
    assert ok('put e7 "a#b"').args["text"] == "a#b"


@pytest.mark.parametrize("line", ['say "\ud800"', 'put e7 "x\udfff"'])
def test_lone_surrogates_are_parse_errors(line: str) -> None:
    err(line)


def test_excerpt_is_safe_to_print() -> None:
    e = err("tap\x1b[2J e1 " + "x" * 200)
    assert "\x1b" not in e.excerpt and "\\x1b" in e.excerpt
    assert len(e.excerpt) <= 80
    assert "\ud800" not in err("\ud800 tap").excerpt


@pytest.mark.parametrize(
    ("verb_line", "limit"),
    [
        ('say "{}"', 2000),
        ('put e1 "{}"', 2000),
        ('pick e1 "{}"', 2000),
        ('find "{}"', 200),
        ('launch "{}"', 255),
    ],
)
def test_caps_at_the_edge_on_decoded_text(verb_line: str, limit: int) -> None:
    assert isinstance(parse_line(verb_line.format("x" * limit), 1), Command)
    assert isinstance(parse_line(verb_line.format("x" * (limit + 1)), 1), ParseError)
    escaped = "\\n" * limit  # 2 source chars per decoded char: the cap counts decoded text
    if verb_line.startswith(("say", "pick", "put")):
        assert isinstance(parse_line(verb_line.format(escaped), 1), Command)


def test_empty_strings() -> None:
    assert ok('put e7 "" replace').args == {"text": "", "at": "replace"}
    for line in ['put e7 ""', 'put e7 "" at start', 'pick e1 ""', 'find ""', 'launch ""', 'ask ""', 'say ""',
                 'done ""', 'fail ""']:  # fmt: skip
        err(line)


def test_plan_comment_example_and_defaults() -> None:
    cmd = ok("scroll window up 1")
    assert (cmd.target, dict(cmd.args)) == (None, {"direction": "up", "amount": 1})
    assert ok('put e7 "x"').args["at"] == "end"
    assert ok("scroll e3 down").args["amount"] == 1


@pytest.mark.parametrize(
    "line", ["tap\re1", "tap\ve1", "tap\fe1", "tap\u00a0e1", "tap\u2028e1", "tap e1\x7f"]
)
def test_only_space_and_tab_separate_tokens(line: str) -> None:
    err(line)


def test_leading_and_trailing_space_and_tab_are_ignored() -> None:
    assert ok(" \t tap e1 \t ") == ok("tap e1")


@pytest.mark.parametrize("line_no", [0, -1, True])
def test_bad_line_numbers_are_parse_errors(line_no: int) -> None:
    assert isinstance(parse_line("tap e1", line_no), ParseError)


def test_command_args_are_read_only() -> None:
    with pytest.raises(TypeError):
        ok("tap e1").args["x"] = 1  # type: ignore[index]


@pytest.mark.timing
def test_long_line_parses_fast() -> None:
    import time

    def best(n: int) -> float:
        out = float("inf")
        for _ in range(5):  # best run: robust to machine load (parallel builds)
            start = time.perf_counter()
            parse_line('say "' + "x" * n + '"', 1)
            parse_line("x" * n, 1)
            parse_line("tap " + "e" * n, 1)
            out = min(out, time.perf_counter() - start)
        return out

    # Linear scaling is the real check; the absolute bound is only a load-tolerant backstop.
    small, large = best(16_000), best(64_000)
    assert large < 8 * max(small, 1e-4)
    assert large < 0.5


def _corpus() -> list[str]:
    rng = random.Random(7)
    lines = [*plan_examples(), "scroll window up 1", 'put e7 "a\\nb"', 'put e7 "" replace', "wait 99999"]
    lines += [_random_line(rng) for _ in range(3000)]
    for _ in range(2000):
        line = list(rng.choice(plan_examples()))
        line.insert(rng.randrange(len(line) + 1), rng.choice(['"', "\\", " ", "x", "#", "9"]))
        lines.append("".join(line))
    return lines


def test_every_command_fits_core_action_and_wire_args() -> None:
    from pydantic import TypeAdapter

    from hc.core.action import Action
    from hc.core.ids import ActionId, AgentId
    from hc.core.refs import AgentRef, AppRef
    from hc.wire.act import Args

    agent, app = (
        AgentRef(id=AgentId("agt_t"), name="T"),
        AppRef(bundle_id="com.example.app", pid=1, name="App"),
    )
    wire_args = TypeAdapter(Args)
    commands = [c for i, line in enumerate(_corpus()) if isinstance(c := parse_line(line, i + 1), Command)]
    assert len(commands) > 50
    for cmd in commands:
        Action(id=ActionId.new(), agent=agent, app=app, verb=cmd.verb, args=cmd.args, target=cmd.target)
        a = cmd.args
        if cmd.verb is Verb.PUT:
            op = {"op": "set", "text": a["text"]} if a["at"] == "replace" else {"op": "insert", **a}
        elif cmd.verb is Verb.KEYS:
            op = {"op": "keys", "combo": a["combo"]}
        elif cmd.verb is Verb.SCROLL:
            op = {"op": "scroll", "direction": a["direction"], "amount": a["amount"]}
        elif cmd.verb is Verb.PICK:
            op = {"op": "pick", "item": a["item"]}
        else:
            continue
        wire_args.validate_python(op, strict=True)


# --- evaluator round 1 -------------------------------------------------------------------------------


@pytest.mark.parametrize("line", ['say "\x9b31m"', 'put e7 "a\x85b" replace', "\x9b2J tap", "tap e1\x85"])
def test_c1_controls_are_parse_errors(line: str) -> None:
    e = err(line)
    assert "\x9b" not in e.excerpt and "\x85" not in e.excerpt


@pytest.mark.parametrize("char", ["\u202e", "\u202a", "\u2066", "\u2069"])
def test_bidi_overrides_inside_strings_are_parse_errors(char: str) -> None:
    e = err(f'say "abc{char}def"')
    assert char not in e.excerpt


@pytest.mark.parametrize("char", ["\u2028", "\u2029"])
def test_unicode_line_separators_inside_strings_are_parse_errors(char: str) -> None:
    err(f'put e7 "a{char}b" replace')
    err(f'say "a{char}b"')


def test_zero_width_joiner_emoji_is_still_allowed() -> None:
    assert ok('say "👩\u200d💻"').args["text"] == "👩\u200d💻"


def test_excerpt_escapes_format_characters() -> None:
    e = err("\u202eunknown")
    assert "\u202e" not in e.excerpt and "\\u202e" in e.excerpt


def test_command_is_explicitly_unhashable() -> None:
    with pytest.raises(TypeError):
        hash(ok("tap e1"))


def test_huge_number_warning_is_honest() -> None:
    assert ok("wait " + HUGE).warnings == ("wait more than 999999999 ms clamped to 2000",)


@pytest.mark.parametrize("line", ['launch "a\\nb"', 'find "a\\nb"'])
def test_launch_and_find_are_single_line(line: str) -> None:
    err(line)


HIDDEN = [
    "\u200b",
    "\u200d",
    "\u202e",
    "\u2066",
    "\ufeff",
    "\u034f",
    "\u3164",
    "\u2800",
    "\u00ad",
    "\U000e0041",
]


@pytest.mark.parametrize("char", HIDDEN, ids=[f"U+{ord(c):04X}" for c in HIDDEN])
def test_launch_refuses_hidden_characters(char: str) -> None:  # F192 D11, M21
    got = parse_line(f'launch "Saf{char}ari"', 1)
    assert isinstance(got, ParseError)
    assert got.message in ("app name holds an invisible, control or unassigned character",
                           "bidirectional override character inside a string")  # fmt: skip
    assert all(unicodedata.category(c) not in ("Cf", "Cc") for c in got.excerpt)  # escaped as today
    ok = parse_line('launch "Google\u00a0Chrome"', 1)  # an NBSP is a space, not hidden (Rev 1 R3)
    assert isinstance(ok, Command) and ok.args["app"] == "Google\u00a0Chrome"
