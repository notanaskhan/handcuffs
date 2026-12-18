"""F053 guardrails (contract Rev 1 § 5, Rev 3 § 3.11; mutants M17): the bring-forward wire pieces stay where
they belong.

- `BringForward` is built only in `hc.act.bring_forward.message_from_ticket`, called only by
  `Dispatcher._ready` (the ticket chain; the F048 registry checks the rest).
- `bring_back` is a non-action restore message: built only by `bring_back_message`, sent only from
  `FocusState.release` (which sends only for a recorded hold). No ticket and no gate decision, because the
  client can only return focus to the home it recorded, while its own hold matches.
- `Action(verb=BRING_FORWARD)` is built only in `focus_action` (the F048 registry's SOURCES).
- Nothing is awaited between `_deliver_bring`'s stop/expiry checks and its write (F034, as for acts).
"""

import ast
from pathlib import Path

from guardrails.test_act_send import call_sites

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
FIX = "Fix: keep the F053 bring-forward path as docs/sprints/F053.md Rev 3 § 3.11 says"


def awaits_between(source: str, function: str) -> list[int]:
    tree = ast.parse(source)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == function)
    check = min(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Attribute) and n.func.attr == "_is_stopped")  # fmt: skip
    sends = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)
             and isinstance(n.value.func, ast.Name) and n.value.func.id == "send"]  # fmt: skip
    assert sends, f"{function} must await send(message)"
    write = min(sends)
    return sorted(n.lineno for n in ast.walk(fn) if isinstance(n, ast.Await) and check < n.lineno < write)


def test_nothing_is_awaited_between_the_bring_checks_and_the_write() -> None:
    source = (HC / "session/act_send.py").read_text(encoding="utf-8")
    assert awaits_between(source, "_deliver_bring") == [], FIX


def test_planted_await_in_the_bring_branch_is_caught() -> None:
    source = (HC / "session/act_send.py").read_text(encoding="utf-8")
    anchor = "            human, record = done.acting\n            self._emit(human)  # disclosed before"
    assert anchor in source
    planted = source.replace(anchor, "            await asyncio.sleep(0)\n" + anchor, 1)
    assert awaits_between(planted, "_deliver_bring") != []


def test_bring_forward_is_built_and_its_builder_called_in_one_place() -> None:
    assert call_sites(HC, "BringForward") == {("act/bring_forward.py", "message_from_ticket")}, FIX
    assert call_sites(HC, "message_from_ticket") == {("act/dispatcher.py", "_ready")}, FIX


def test_bring_back_is_built_and_sent_in_one_place() -> None:
    assert call_sites(HC, "BringBack") == {("act/bring_forward.py", "bring_back_message")}, FIX
    assert call_sites(HC, "bring_back_message") == {("session/session_focus.py", "release")}, FIX
