"""F069 brain-side guardrails (docs/sprints/F069.md § 5, Rev 2 R2.7, R2.13; ADR 0049), with planted metas.

- G-O4: every test that spawns the real hc-client turns the overlay off (no window in a test); the brain never
  keeps or names the switch, so a real run always has its cursor.
- G-O5: in `ActSender.deliver` the cursor's overlay is awaited before the result is registered, and nothing is
  awaited between the LAST stop check and the act's write (F034).
- G-O10: no `Dispatched` (`done`) is ever formatted into a log or an emitted line (the cursor is screen
  geometry).
"""

import ast
from pathlib import Path

from hc.cli.spawn import CLIENT_ENV_KEEP, client_env

ROOT = Path(__file__).resolve().parents[2]
HC = ROOT / "brain/hc"
OFF = "HC_" + "OVERLAY"  # in pieces, so the scans below never match this file
TAP_OFF = "HC_" + "STOP_TAP"
FIX = "Fix: keep the overlay as docs/sprints/F069.md § 5 says"


# --- G-O4 -------------------------------------------------------------------------------------------------


def spawners_without_the_switch(files: dict[str, str]) -> list[str]:
    """Test files that turn the stop tap off for a real client but leave its overlay on."""
    return sorted(name for name, text in files.items() if TAP_OFF in text and OFF not in text)


def _test_files() -> dict[str, str]:
    out: dict[str, str] = {}
    for base, pattern in ((ROOT / "tests", "*.py"), (ROOT / "app/Tests", "*.swift")):
        for path in base.rglob(pattern):
            if path.name in ("test_overlay_static.py", "test_stop_tap_env.py") or "StopTap" in path.name:
                continue  # the switches' own tests name them on purpose
            out[path.relative_to(ROOT).as_posix()] = path.read_text(encoding="utf-8")
    return out


def test_every_real_client_spawn_turns_the_overlay_off() -> None:
    assert spawners_without_the_switch(_test_files()) == [], FIX


def test_planted_spawn_without_the_switch_is_caught() -> None:
    planted = {"tests/e2e/x.py": f'env = dict(env, {TAP_OFF}="off")'}
    assert spawners_without_the_switch(planted) == ["tests/e2e/x.py"]
    assert spawners_without_the_switch({"y.py": f'env = dict(env, {TAP_OFF}="off", {OFF}="off")'}) == []


def test_the_brain_never_keeps_or_names_the_switch() -> None:
    assert OFF not in CLIENT_ENV_KEEP
    named = [p.relative_to(HC).as_posix() for p in HC.rglob("*.py") if OFF in p.read_text(encoding="utf-8")]
    assert named == [], FIX
    env = client_env(5, Path("/tmp/s.sock"), {"HOME": "/Users/x", OFF: "off", "PATH": "/bin"})
    assert OFF not in env


# --- G-O5 -------------------------------------------------------------------------------------------------


def _deliver(source: str) -> ast.AsyncFunctionDef:
    tree = ast.parse(source)
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "deliver")


def _lines(node: ast.AST, attr: str) -> list[int]:
    return sorted(
        n.lineno
        for n in ast.walk(node)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr
    )


def order_problems(source: str) -> list[str]:
    deliver = _deliver(source)
    problems: list[str] = []
    moves = _lines(deliver, "move")
    expects = _lines(deliver, "expect")
    checks = _lines(deliver, "_is_stopped")
    writes = sorted(
        n.lineno
        for n in ast.walk(deliver)
        if isinstance(n, ast.Await)
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Name)
        and n.value.func.id == "send"
    )
    if len(moves) != 1 or not expects or not checks or not writes:
        return ["deliver must move the cursor once, register, check the stop and write"]
    write = writes[0]
    last_check = max(c for c in checks if c < write) if any(c < write for c in checks) else None
    if not moves[0] < expects[0]:
        problems.append("the cursor's overlay must come before the result is registered")
    if last_check is None or not moves[0] < last_check:
        problems.append("the cursor's overlay must come before the last stop check")
    awaits = [n.lineno for n in ast.walk(deliver) if isinstance(n, ast.Await)]
    if last_check is not None and any(last_check < a < write for a in awaits):
        problems.append("nothing may be awaited between the last stop check and the write")
    return problems


def _source() -> str:
    return (HC / "session/act_send.py").read_text(encoding="utf-8")


def test_the_cursor_goes_first_and_the_write_stays_check_close() -> None:
    assert order_problems(_source()) == [], FIX


def _line(source: str, text: str) -> str:
    """The whole source line holding `text`, with its own indentation."""
    return next(line for line in source.splitlines() if line.strip().startswith(text))


def test_planted_await_after_the_last_check_is_caught() -> None:
    source = _source()
    line = _line(source, "send = self._send")
    indent = line[: len(line) - len(line.lstrip())]
    planted = source.replace(line + "\n", f"{indent}await asyncio.sleep(0)\n{line}\n", 1)
    assert planted != source and order_problems(planted) == [
        "nothing may be awaited between the last stop check and the write"
    ]


def test_planted_overlay_after_the_write_is_caught() -> None:
    source = _source()
    move = _line(source, "await self.overlay.move(agent, done.cursor)")
    human = _line(source, "human, record = done.acting")
    moved = human[: len(human) - len(human.lstrip())] + move.lstrip()  # at the write's own indentation
    planted = source.replace(move + "\n", "", 1).replace(human + "\n", human + "\n" + moved + "\n", 1)
    assert planted != source and len(_lines(_deliver(planted), "move")) == 1
    assert "the cursor's overlay must come before the result is registered" in order_problems(planted)


def test_planted_overlay_between_register_and_check_is_caught() -> None:
    source = _source()
    move = _line(source, "await self.overlay.move(agent, done.cursor)")
    expect = _line(source, "future = self.results.expect(agent, action_id)")
    planted = source.replace(move + "\n", "", 1).replace(expect + "\n", expect + "\n" + move + "\n", 1)
    assert planted != source and len(_lines(_deliver(planted), "move")) == 1
    assert "the cursor's overlay must come before the result is registered" in order_problems(planted)


# --- G-O10 ------------------------------------------------------------------------------------------------

LOGGERS = {"debug", "info", "warning", "error", "exception", "critical", "_emit", "emit", "out", "err"}
NAMES = {"done", "dispatched"}


def logged_dispatched(source: str) -> list[int]:
    """Lines where a `done`/`dispatched` object itself (not a field, not a helper's result) is formatted into
    a log or emitted line: passed as an argument, put in an f-string, or given to repr/str/format."""
    hits: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, (ast.Attribute, ast.Name))):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
        if name in LOGGERS and any(_formats_whole(arg) for arg in node.args):
            hits.append(node.lineno)
    return hits


def _whole(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id in NAMES


def _formats_whole(arg: ast.AST) -> bool:
    if _whole(arg):
        return True
    for inner in ast.walk(arg):
        if isinstance(inner, ast.FormattedValue) and _whole(inner.value):
            return True
        formatter = isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name)
        if formatter and inner.func.id in {"repr", "str", "format"} and any(_whole(a) for a in inner.args):  # type: ignore[attr-defined]
            return True
    return False


def test_no_dispatched_is_logged() -> None:
    hits = {}
    for path in sorted([*HC.glob("session/*.py"), *HC.glob("act/*.py")]):
        found = logged_dispatched(path.read_text(encoding="utf-8"))
        if found:
            hits[path.relative_to(HC).as_posix()] = found
    assert hits == {}, FIX


def test_planted_dispatched_log_is_caught() -> None:
    assert logged_dispatched('log.debug("%r", done)\n') == [1]
    assert logged_dispatched('self._emit(f"{done}")\n') == [1]
    assert logged_dispatched('self._emit(f"{done.event}")\n') == []
    assert logged_dispatched("io.out(record(action, done))\n") == []
    assert logged_dispatched('log.warning("x %s", repr(done))\n') == [1]
