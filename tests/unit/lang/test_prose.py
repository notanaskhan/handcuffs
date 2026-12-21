"""fix-planner-prose: a planner line that is prose or markup is told apart from a malformed action line.

Seen live 2026-12-21 (claude-sonnet-5-5, "open youtube in chrome"): the answer mixed sentences and fake
tool-call markup with action lines. Those lines never run either way; prose is dropped quietly (a `skipped`
parse span), while a line that looks like an action stays a ParseError.
"""

import pytest

from hc.core.action import Verb
from hc.lang.parser import VERB_WORDS, ParseError, parse_line
from hc.lang.prose import is_prose

LIVE_PROSE = [
    "Chrome is already open, so I'll go to YouTube through the address bar.",
    "<invoke>",
    "</invoke>",
    "Actually, I'll write the actions directly.",
]
PROSE = [
    *LIVE_PROSE,
    '<invoke name="tap">',
    '<parameter name="ref">e8</parameter>',
    "```",
    "```text",
    "**Plan:**",
    "I'll tap the address bar.",
    "Здравствуйте, открываю YouTube.",
    "---",
    "> Note: the field is empty.",
    "Éclair is the next item.",
    "1) Open the menu, then continue.",
]
ACTION_SHAPED = [
    "tap e8 e9",
    "tapp e8",
    "click e8",
    "Tap e8",
    "TAP e8",
    "- tap e8",
    "1. tap e8",
    "`tap e8`",
    "<tap e8>",
    "bring_forward",
    "blorp \x1b[31m",
    "put e8 youtube.com",
    "Done.",
    'say "unterminated',
    "look extra",
]


@pytest.mark.parametrize("line", PROSE)
def test_prose_and_markup_lines_are_prose(line: str) -> None:
    assert isinstance(parse_line(line, 1), ParseError)
    assert is_prose(line)


@pytest.mark.parametrize("line", ACTION_SHAPED)
def test_action_shaped_malformed_lines_are_not_prose(line: str) -> None:
    assert isinstance(parse_line(line, 1), ParseError)
    assert not is_prose(line)


@pytest.mark.parametrize("line", ["", "   ", "\t", "# a comment", "tap e8", 'say "hi"', "look"])
def test_blank_comment_and_valid_lines_are_not_prose(line: str) -> None:
    assert not is_prose(line)


def test_non_text_is_not_prose() -> None:
    assert not is_prose(None)  # type: ignore[arg-type]
    assert not is_prose(42)  # type: ignore[arg-type]


def test_every_planner_verb_any_case_is_never_prose() -> None:
    planner = {v.value for v in Verb} - {Verb.BRING_FORWARD.value}
    assert planner == VERB_WORDS
    for verb in VERB_WORDS:
        for word in (verb, verb.upper(), verb.capitalize()):
            assert not is_prose(f"{word} nonsense ~~"), word
            assert not is_prose(f"* {word}: nonsense"), word
