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
    "```",
    "```text",
    "**Plan:**",
    "I'll tap the address bar.",
    "Здравствуйте, открываю YouTube.",
    "---",
    "> The field is empty.",
    "Éclair is the next item.",
    "1) Then continue with the menu.",
    "The page is loading.",
    "So I'll open it now.",
    "Let me think about this.",
    "Here's the plan:",
    "I can't see a YouTube tab.",
    "\u00a0Chrome is already open.",
    "\ufeffActually, I'll write the actions directly.",
    "\u3000<invoke>",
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
    # evaluator MEDIUM 1: capitalised, misspelt or non-verb action words
    "Click e8",
    "Tapp e8",
    "TAPP e8",
    "Press return",
    'Type "hello"',
    "Scroll down",
    "Clicking e8 now",
    "Tapp the address bar",
    "Lok",
    "Scrol down",
    "Laucnh Safari",
    "Wiat 500",
    # evaluator MEDIUM 2: behind a bullet, numbering, fence or markup
    "- click e8",
    "- tapp e8",
    "1. tapp e8",
    "`click e8`",
    "* press e8",
    "- Click the button",
    "2) Open the menu, then continue.",
    "> Note: the field is empty.",
    '<invoke name="tap">',
    '<parameter name="ref">e8</parameter>',
    # evaluator LOW 3: leading Unicode whitespace and format characters
    "\u00a0tapp e8",
    "\u3000tapp e8",
    "\u2003tapp e8",
    "\u200btapp e8",
    "\ufefftapp e8",
    "\u00a0Press return",
    "\u200bClick the button",
    # evaluator LOW 4: look-alike, fullwidth and non-Latin verbs
    "\u0422ap e8",
    "\uff54\uff41\uff50 e8",
    "\u0442\u0430\u043f e8",
    "\u30bf\u30c3\u30d7 e8",
    "\u70b9\u51fb e8",
    "\u70b9\u51fb \u201cOK\u201d",
    "Tap \u04358",
    # evaluator LOW 5: only a quoted string
    '"youtube.com"',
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
    planner = {v.value for v in Verb} - {Verb.BRING_FORWARD.value, Verb.FILE.value, Verb.INTEGRATION.value}
    assert planner == VERB_WORDS
    for verb in VERB_WORDS:
        for word in (verb, verb.upper(), verb.capitalize()):
            assert not is_prose(f"{word} nonsense ~~"), word
            assert not is_prose(f"* {word}: nonsense"), word
