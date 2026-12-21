"""F049 guardrails (contract § 6 G1, G5, G7; Rev 3 W1 (b)/(d)), each with a planted meta test.

- G5: in `ActSender.deliver`, nothing is awaited between the stop check and the socket write (F034 note).
- G1: `outbox.put(` only in `Dispatcher._ready`; `outbox.take(` only in `BrainServer.send`; `ActSender(` only
  in `cli/run_cmd.py`; `LiveBinding(` only in the dispatcher.
- W1: no production code allows a test-build client (`allow_test_client=True`) or names the harness.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HC = ROOT / "brain/hc"
FIX = "Fix: keep the F049 act path as docs/sprints/F049.md § 1.2 and § 6 say"


def _calls(tree: ast.AST, attr: str) -> list[tuple[str, int]]:
    """(enclosing function, line) for every `<x>.<attr>(` / `<attr>(` call."""
    found: list[tuple[str, int]] = []

    def visit(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner = child.name
            if isinstance(child, ast.Call):
                func = child.func
                name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
                if name == attr:
                    found.append((inner, child.lineno))
            visit(child, inner)

    visit(tree, "<module>")
    return found


def call_sites(root: Path, attr: str, receiver: str | None = None) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for scope, _ in _calls(tree, attr):
            if receiver is None or receiver in path.read_text(encoding="utf-8"):
                out.add((str(path.relative_to(root)), scope))
    return out


def awaits_between_check_and_send(source: str) -> list[int]:
    """Lines of awaits in `deliver` after the `_is_stopped()` check and before `await send(...)`."""
    tree = ast.parse(source)
    deliver = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "deliver")
    check = min(
        n.lineno
        for n in ast.walk(deliver)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "_is_stopped"
    )
    sends = [
        n
        for n in ast.walk(deliver)
        if isinstance(n, ast.Await)
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Name)
        and n.value.func.id == "send"
    ]
    assert sends, "deliver must await send(act)"
    write = min(n.lineno for n in sends)
    return sorted(
        n.lineno for n in ast.walk(deliver) if isinstance(n, ast.Await) and check < n.lineno < write
    )


def test_nothing_is_awaited_between_the_stop_check_and_the_write() -> None:
    source = (HC / "session/act_send.py").read_text(encoding="utf-8")
    assert awaits_between_check_and_send(source) == [], FIX


def test_planted_await_between_check_and_write_is_caught() -> None:
    source = (HC / "session/act_send.py").read_text(encoding="utf-8")
    planted = source.replace(
        "            send = self._send\n",
        "            await asyncio.sleep(0)\n            send = self._send\n",
        1,
    )
    assert planted != source
    assert awaits_between_check_and_send(planted) != []  # mutant M28


def test_outbox_put_and_take_have_one_site_each() -> None:
    puts = {site for site in call_sites(HC, "put") if "outbox" in (HC / site[0]).read_text()}
    assert puts == {("act/dispatcher.py", "_ready")}, FIX
    takes = {site for site in call_sites(HC, "take") if site[0] in ("server/server.py", "wire/outbox.py")}
    assert ("server/server.py", "send") in takes, FIX


def test_the_sender_and_the_binding_are_built_in_one_place_each() -> None:
    # F120: one per CLI run, and one per Live-capable app tree (hc.cli.app_live.TreeLive.build_sender)
    assert call_sites(HC, "ActSender") == {("cli/run_cmd.py", "run_task"),
                                           ("cli/app_live.py", "build_sender")}, FIX  # fmt: skip
    assert call_sites(HC, "LiveBinding") == {("act/dispatcher.py", "_ready")}, FIX


def harness_violations(root: Path) -> list[str]:
    bad = ("allow_test_client=True", "HC_LIVE_HARNESS", ".build-harness")
    return [
        f"{path.relative_to(root)}: {word}"
        for path in sorted(root.rglob("*.py"))
        for word in bad
        if word in path.read_text(encoding="utf-8")
    ]


def test_no_production_code_allows_a_test_client_or_names_the_harness() -> None:
    assert harness_violations(HC) == [], FIX


def test_planted_test_client_allowance_is_caught(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text("server = make(allow_test_client=True)\n", encoding="utf-8")
    assert harness_violations(tmp_path) == ["x.py: allow_test_client=True"]  # mutant M51
