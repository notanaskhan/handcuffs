"""F183 G3/G5 (docs/sprints/F183.md § 5): the Live card can only ask, never approve or run a countdown.

- `hc/session/live_confirm.py` never names Tier.HEADS_UP, tier_for, Approved, HeadsUpApproved, approve or
  confirmed, never calls `.submit(`, `.reset(` or `.cancel_all(` (the queue's intake, re-open and stop belong
  to the queue, the stop switch and the session owner), and builds its ConfirmRequest with the injected policy
  `tier=self._tier(decision)` (F153 G-C5; the default `must_only` returns Tier.MUST).
- `ConfirmQueue(` is built in production only in `hc/cli/run_cmd.py::_live_confirm`, which is called only in
  the `if armed:` block of `run_task`, and (F153) per task in `hc/cli/app_tasks.py::_pop_up` with the pop-up's
  AppPrompter; no production code calls `ConfirmQueue.reset` (`queue.reset(`).
- `run_main` / `session_main` never set the `prompter` / `confirm_clock` test seams; only run_cmd and
  app_tasks pass `card=` to run_one.
- F153 G-C5: `pop_up_tier` is named only in `app/confirm_tier.py` (its definition) and `cli/app_tasks.py`;
  run_cmd never passes `tier=` to LiveConfirm.
Each check has a planted meta test.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
LIVE_CONFIRM = "session/live_confirm.py"
RUN_CMD = "cli/run_cmd.py"
APP_TASKS = "cli/app_tasks.py"
APP_TURN = "cli/app_turn.py"  # F185: the task body (run_one)
QUEUE_SITES = {(RUN_CMD, "_live_confirm"), (APP_TASKS, "_pop_up")}
POP_UP_TIER_FILES = {"app/confirm_tier.py", APP_TASKS}
BANNED_NAMES = ("HEADS_UP", "tier_for", "Approved", "HeadsUpApproved", "approve", "confirmed")
BANNED_CALLS = ("submit", "reset", "cancel_all")
FIX = "Fix: the card only asks; approvals come from ConfirmQueue.confirm (docs/sprints/F183.md § 5)"


def _names(tree: ast.AST) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            out.append((node.lineno, node.id))
        elif isinstance(node, ast.Attribute):
            out.append((node.lineno, node.attr))
        elif isinstance(node, ast.alias):
            out.append((0, node.name.rsplit(".", 1)[-1]))
    return out


def card_violations(source: str) -> list[str]:
    tree = ast.parse(source)
    found = [
        f"{LIVE_CONFIRM}:{line}: names {name}. {FIX}" for line, name in _names(tree) if name in BANNED_NAMES
    ]
    requests = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in BANNED_CALLS:
            found.append(f"{LIVE_CONFIRM}:{node.lineno}: calls .{func.attr}(. {FIX}")
        if isinstance(func, ast.Name) and func.id == "ConfirmRequest":
            requests += 1
            tiers = [ast.unparse(k.value) for k in node.keywords if k.arg == "tier"]
            if tiers != ["self._tier(decision)"]:
                found.append(
                    f"{LIVE_CONFIRM}:{node.lineno}: ConfirmRequest without tier=self._tier(decision). {FIX}"
                )
    if requests != 1:
        found.append(f"{LIVE_CONFIRM}: expected exactly one ConfirmRequest(, found {requests}. {FIX}")
    return found


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    return [
        n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] == name
    ]


def queue_violations(sources: dict[str, str]) -> list[str]:
    found: list[str] = []
    for rel, source in sorted(sources.items()):
        tree = ast.parse(source)
        if rel == "session/confirm.py":
            continue
        for call in _calls(tree, "ConfirmQueue"):
            scope = _scope(tree, call)
            if (rel, scope) not in QUEUE_SITES:
                found.append(f"{rel}:{call.lineno}: builds a ConfirmQueue in {scope}. Fix: only run_cmd's "
                             "_live_confirm, after arming (F183), or app_tasks' _pop_up (F153)")  # fmt: skip
        for call in _calls(tree, "run_one"):
            if rel not in (RUN_CMD, APP_TURN) and any(k.arg == "card" for k in call.keywords):
                found.append(f"{rel}:{call.lineno}: passes a card to run_one. Fix: only `hc run` once armed "
                             "Live (F183) and the app tree's pop-up (F153)")  # fmt: skip
        if rel not in POP_UP_TIER_FILES and any(name == "pop_up_tier" for _, name in _names(tree)):
            found.append(
                f"{rel}: names pop_up_tier. Fix: only the app tree's pop-up may ask a heads-up (F153 G-C5)"
            )
        if rel == RUN_CMD:
            for call in _calls(tree, "LiveConfirm"):
                if any(k.arg == "tier" for k in call.keywords):
                    found.append(f"{rel}:{call.lineno}: passes tier= to LiveConfirm. Fix: the terminal stays "
                                 "must_only (F153 G-C5)")  # fmt: skip
        for call in _calls(tree, "reset"):
            if "queue" in ast.unparse(call.func).lower():
                found.append(
                    f"{rel}:{call.lineno}: re-opens a ConfirmQueue. Fix: never inside a run (F183 I6)"
                )
    run_cmd = ast.parse(sources[RUN_CMD])
    for call in _calls(run_cmd, "_live_confirm"):
        if not _under_armed_if(run_cmd, call):
            found.append(f"{RUN_CMD}:{call.lineno}: _live_confirm outside `if armed:`. Fix: build the card "
                         "once the run is armed Live (F183 G3)")  # fmt: skip
    for fn in ast.walk(run_cmd):
        if isinstance(fn, ast.FunctionDef) and fn.name == "run_main":
            text = ast.unparse(fn)
            if "prompter" in text or "confirm_clock" in text:
                found.append(
                    f"{RUN_CMD}: run_main sets a confirm test seam. Fix: production uses the defaults"
                )
    for fn in ast.walk(ast.parse(sources["cli/session_cmd.py"])):
        if (
            isinstance(fn, ast.FunctionDef)
            and fn.name == "session_main"
            and "confirm_clock" in ast.unparse(fn)
        ):
            found.append(
                "cli/session_cmd.py: session_main sets a confirm test seam. Fix: production uses the defaults"
            )
    return found


def _scope(tree: ast.AST, target: ast.AST) -> str:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and any(
            n is target for n in ast.walk(node)
        ):
            inner = _scope_in(node, target)
            return inner or node.name
    return "<module>"


def _scope_in(fn: ast.AST, target: ast.AST) -> str | None:
    for node in ast.iter_child_nodes(fn):
        for sub in ast.walk(node):
            if isinstance(sub, ast.FunctionDef | ast.AsyncFunctionDef) and any(
                n is target for n in ast.walk(sub)
            ):
                return sub.name
    return None


def _under_armed_if(tree: ast.AST, call: ast.Call) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.If) or ast.unparse(node.test) != "armed":
            continue
        if any(n is call for stmt in node.body for n in ast.walk(stmt)):
            return True
    return False


def production() -> dict[str, str]:
    return {p.relative_to(HC).as_posix(): p.read_text(encoding="utf-8") for p in sorted(HC.rglob("*.py"))}


def test_real_card_is_clean() -> None:
    assert card_violations((HC / LIVE_CONFIRM).read_text(encoding="utf-8")) == []


def test_real_tree_builds_the_queue_only_after_arming() -> None:
    assert queue_violations(production()) == []


# --- planted meta tests -------------------------------------------------------------------------------------

CARD = (HC / LIVE_CONFIRM).read_text(encoding="utf-8")


def test_planted_heads_up_tier_fails() -> None:
    planted = CARD.replace("tier=self._tier(decision)", "tier=tier_for(decision)")
    assert planted != CARD
    found = card_violations(planted)
    assert any("tier_for" in v for v in found) and any("without tier=self._tier" in v for v in found)


def test_planted_pop_up_tier_in_run_cmd_fails() -> None:  # mutant M29
    sources = production()
    before = sources[RUN_CMD]
    sources[RUN_CMD] = before.replace(
        "armed=lambda: live.armed,", "armed=lambda: live.armed, tier=pop_up_tier,"
    )
    assert sources[RUN_CMD] != before
    found = queue_violations(sources)
    assert any("names pop_up_tier" in v for v in found) and any("passes tier=" in v for v in found)


def test_planted_session_main_clock_seam_fails() -> None:
    sources = production()
    before = sources["cli/session_cmd.py"]
    sources["cli/session_cmd.py"] = before.replace(
        "app_stop_fd=stop_fd, live_capable=live)",
        "app_stop_fd=stop_fd, live_capable=live, confirm_clock=None)",
    )
    assert sources["cli/session_cmd.py"] != before
    assert any("session_main sets a confirm test seam" in v for v in queue_violations(sources))


def test_planted_own_approval_fails() -> None:
    planted = CARD + "\n\ndef bad(r):\n    return Approved(r.action_id, r.decision_id)\n"
    assert any("Approved" in v for v in card_violations(planted))


def test_planted_queue_intake_and_reset_fail() -> None:
    planted = CARD + "\n\nasync def bad(q, r):\n    q.reset()\n    return await q.submit(r)\n"
    found = card_violations(planted)
    assert any(".submit(" in v for v in found) and any(".reset(" in v for v in found)


def test_planted_queue_outside_run_cmd_fails() -> None:
    sources = production()
    sources["cli/session_cmd.py"] += "\n\ndef bad(p):\n    return ConfirmQueue(p)\n"
    assert any("session_cmd.py" in v and "builds a ConfirmQueue" in v for v in queue_violations(sources))


def test_planted_unguarded_card_fails() -> None:
    sources = production()
    before = sources[RUN_CMD]
    sources[RUN_CMD] = before.replace("if armed:", "if True:")
    assert sources[RUN_CMD] != before
    assert any("outside `if armed:`" in v for v in queue_violations(sources))


def test_planted_reset_and_seam_fail() -> None:
    sources = production()
    sources["session/stop.py"] += "\n\ndef bad(queue):\n    queue.reset()\n"
    sources[RUN_CMD] = sources[RUN_CMD].replace(
        "client=client_path(os.environ),", "client=client_path(os.environ), prompter=None,"
    )
    found = queue_violations(sources)
    assert any("re-opens a ConfirmQueue" in v for v in found) and any("test seam" in v for v in found)


def test_planted_card_in_the_app_tree_fails() -> None:
    sources = production()
    sources["cli/session_cmd.py"] += (
        "\n\nasync def bad(s):\n    return await run_one(s, 't', None, card=object())\n"
    )
    assert any("session_cmd.py" in v and "passes a card" in v for v in queue_violations(sources))
