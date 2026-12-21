"""F153 guardrails for the confirmation pop-up's brain side (docs/sprints/F153.md § 5, Rev 2 R1, Rev 2.1).

- G-C2: in `cli/session_cmd.py` the prompter is reached only through `tasks.on_confirm(` inside the
  `ConfirmView | ConfirmReply` branch of `Tree.on_message`; nothing else there names `on_confirm`,
  `on_reply` or `on_view`; `hc/app/voice*.py` never imports the prompter or the confirm messages (voice is
  never an answer).
- G-C3: `PanelAnswer.<member>` and `PanelAnswer(` appear only in `app/prompter.py` and
  `session/confirm_types.py` (the judge); nothing else can produce a pop-up answer.
- G-C6 (as replaced by F120, contract § 0.2): `Tree.live` returns exactly `self.lives()` and `Tree.act_sender`
  exactly `self.lives.sender` (the tree's TreeLive, hc.cli.app_live); no other `def live` / `def act_sender`
  in brain/hc; no subclass of Tree; no assignment to an attribute named `live` or `act_sender` (except the
  pinned unrelated sites below); no `setattr` naming either or with a non-literal name; no `__dict__` write;
  the only Live `SessionConfig` field is `live_capable`, and `session_main` names Live only as
  `take_live` / `live_capable` (guardrails G-L1/G-L2 in tests/guardrails/app_live.py hold the rest).
- G-C7: `cli/app_tasks.py` passes exactly `live=tree.live` and `acts=tree.act_sender(link)` to
  `build_session`, `armed=tree.live` and `tier=pop_up_tier` to `LiveConfirm`, registers the task's queue
  with the switch and unregisters it in a `finally`.
- G-B5 (extended): `app/prompter.py` and `app/confirm_card.py` open no file or terminal.
Each rule has a planted meta test.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
HC = ROOT / "brain/hc"
SESSION_CMD = "cli/session_cmd.py"
APP_TASKS = "cli/app_tasks.py"
APP_TURN = "cli/app_turn.py"  # F185: the task body
SEAMS = ("live", "act_sender")
# Attributes named `live` that have nothing to do with the tree (pinned: a new one must be looked at).
UNRELATED = {("safety/risk_memory.py", "slots.live"), ("session/confirm_heads_up.py", "self.live"),
             ("session/confirm_heads_up.py", "shown.live")}  # fmt: skip
PANEL_FILES = {"app/prompter.py", "session/confirm_types.py"}
NO_FILES = ("app/prompter.py", "app/confirm_card.py")
FIX = "Fix: docs/sprints/F153.md § 5 / Rev 2 R1, docs/sprints/F120.md § 0.2"
SEAM_BODIES = {"live": "self.lives()", "act_sender": "self.lives.sender"}  # F120
CONFIG_LIVE = {"live_capable"}  # F120: the one Live field (set only in session_main, from take_live)


def production() -> dict[str, str]:
    return {p.relative_to(HC).as_posix(): p.read_text(encoding="utf-8") for p in sorted(HC.rglob("*.py"))}


def _returns(fn: ast.FunctionDef) -> list[ast.stmt]:
    body = list(fn.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]  # the docstring
    return body


def seam_violations(sources: dict[str, str]) -> list[str]:  # G-C6
    found: list[str] = []
    for rel, source in sources.items():
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and any(
                ast.unparse(b).split(".")[-1] == "Tree" for b in node.bases
            ):
                found.append(f"{rel}:{node.lineno}: subclasses Tree. {FIX}")
            if (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and node.name in SEAMS
                and rel != SESSION_CMD
            ):
                found.append(f"{rel}:{node.lineno}: defines {node.name}. {FIX}")
            if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for sub in ast.walk(target):
                        if isinstance(sub, ast.Attribute) and sub.attr in SEAMS and \
                                (rel, ast.unparse(sub)) not in UNRELATED:  # fmt: skip
                            found.append(f"{rel}:{node.lineno}: assigns {ast.unparse(sub)}. {FIX}")
                        if isinstance(sub, ast.Subscript) and "__dict__" in ast.unparse(sub.value):
                            found.append(f"{rel}:{node.lineno}: writes through __dict__. {FIX}")
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "setattr" and len(node.args) >= 2:
                name = node.args[1]
                if not isinstance(name, ast.Constant) or name.value in SEAMS:
                    found.append(f"{rel}:{node.lineno}: setattr with {ast.unparse(name)}. {FIX}")
    tree = ast.parse(sources[SESSION_CMD])
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Tree":
            methods = {f.name: f for f in node.body if isinstance(f, ast.FunctionDef)}
            for name, expected in SEAM_BODIES.items():
                fn = methods.get(name)
                body = _returns(fn) if fn is not None else []
                value = body[0].value if len(body) == 1 and isinstance(body[0], ast.Return) else None
                if value is None or ast.unparse(value) != expected:
                    found.append(f"{SESSION_CMD}: Tree.{name} must return {expected}. {FIX}")
        if isinstance(node, ast.ClassDef) and node.name == "SessionConfig":
            for item in node.body:
                if (
                    isinstance(item, ast.AnnAssign)
                    and ast.unparse(item.target) not in CONFIG_LIVE
                    and any(s in ast.unparse(item.target) for s in ("live", "act_sender", "acts", "armed"))
                ):
                    found.append(
                        f"{SESSION_CMD}:{item.lineno}: SessionConfig.{ast.unparse(item.target)}. {FIX}"
                    )
        if isinstance(node, ast.FunctionDef) and node.name == "session_main":
            text = ast.unparse(node).replace("take_live", "").replace("live_capable=live", "")
            text = text.replace("live = (", "").replace("live = ", "")
            if any(s in text for s in SEAMS):
                found.append(f"{SESSION_CMD}: session_main names a Live seam. {FIX}")
    return found


def wiring_violations(source: str) -> list[str]:  # G-C7
    """`source` is cli/app_tasks.py and cli/app_turn.py together (F185 moved the task body to app_turn)."""
    found: list[str] = []
    tree = ast.parse(source)
    want = {"build_session": {"live": "tree.live", "acts": "tree.act_sender(link)"},
            "LiveConfirm": {"armed": "tree.live", "tier": "pop_up_tier"},
            "AppPrompter": {"retired": "self._retired"}}  # fmt: skip
    seen = {name: 0 for name in want}
    calls = {ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func).split(".")[-1]
            if name in want:
                seen[name] += 1
                got = {k.arg: ast.unparse(k.value) for k in node.keywords if k.arg in want[name]}
                if got != want[name]:
                    found.append(f"{APP_TASKS}:{node.lineno}: {name} keywords {got} != {want[name]}. {FIX}")
    found += [f"{APP_TASKS}: no {name}( call. {FIX}" for name, n in seen.items() if n != 1]
    registered = {
        "self.switch.register_queue(queue, self._err)",
        "ctx.scope.register_queue(queue, self._err)",
    }
    closed = any(
        isinstance(node, ast.FunctionDef) and node.name == "_close_card"
        and "self.switch.unregister_queue(self._queue)" in ast.unparse(node)
        for node in ast.walk(tree)
    )  # fmt: skip
    in_finally = any(
        isinstance(node, ast.Try) and any("ctx.close_card()" in ast.unparse(stmt) for stmt in node.finalbody)
        for node in ast.walk(tree)
    )
    if not registered <= calls or not closed or not in_finally:
        found.append(f"{APP_TASKS}: the task's queue must be registered (switch and scope) and unregistered "
                     "in a "
                     f"finally. {FIX}")  # fmt: skip
    return found


def wiring_source() -> str:
    sources = production()
    return sources[APP_TASKS] + "\n\n" + sources[APP_TURN]


def route_violations(sources: dict[str, str]) -> list[str]:  # G-C2, G-C3, G-B5
    found: list[str] = []
    tree = ast.parse(sources[SESSION_CMD])
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.If)
            and ast.unparse(node.test) == "isinstance(message, ConfirmView | ConfirmReply)"
            and [ast.unparse(s) for s in node.body] == ["self.tasks.on_confirm(message)"]
        ):
            allowed |= {id(n) for s in node.body for n in ast.walk(s)}
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in ("on_confirm", "on_reply", "on_view")
            and (id(node) not in allowed)
        ):
            found.append(f"{SESSION_CMD}:{node.lineno}: names {node.attr} outside the confirm branch. {FIX}")
    for rel, source in sources.items():
        mod = ast.parse(source)
        if rel.startswith("app/voice"):
            for node in ast.walk(mod):
                if isinstance(node, ast.ImportFrom) and node.module in (
                    "hc.app.prompter",
                    "hc.app.confirm_messages",
                ):
                    found.append(f"{rel}:{node.lineno}: voice imports {node.module}. {FIX}")
        if rel not in PANEL_FILES:
            for node in ast.walk(mod):
                if isinstance(node, ast.Attribute) and ast.unparse(node.value) == "PanelAnswer":
                    found.append(f"{rel}:{node.lineno}: produces PanelAnswer.{node.attr}. {FIX}")
                if isinstance(node, ast.Call) and ast.unparse(node.func) == "PanelAnswer":
                    found.append(f"{rel}:{node.lineno}: builds a PanelAnswer. {FIX}")
        if rel in NO_FILES:
            for node in ast.walk(mod):
                if isinstance(node, ast.Call) and ast.unparse(node.func) in (
                    "open",
                    "os.open",
                    "open_tty",
                    "io.open",
                ):
                    found.append(f"{rel}:{node.lineno}: opens a file. {FIX}")
    return found


def test_real_tree_is_clean() -> None:
    sources = production()
    assert seam_violations(sources) == []
    assert wiring_violations(wiring_source()) == []
    assert route_violations(sources) == []


# --- planted meta tests (one per clause) --------------------------------------------------------------------


def _planted(rel: str, old: str, new: str) -> dict[str, str]:
    sources = production()
    assert old in sources[rel], old
    sources[rel] = sources[rel].replace(old, new)
    return sources


def test_planted_live_true_fails() -> None:
    sources = _planted(SESSION_CMD, "        return self.lives()\n", "        return True\n")
    assert any("Tree.live must return" in v for v in seam_violations(sources))


def test_planted_act_sender_fails() -> None:
    sources = _planted(SESSION_CMD, "        return self.lives.sender\n", "        return link\n")
    assert any("Tree.act_sender must return" in v for v in seam_violations(sources))


def test_planted_attribute_assignment_fails() -> None:  # mutant M36's cousin: a production override
    sources = production()
    sources[APP_TASKS] += "\n\ndef bad(tree):\n    tree.live = lambda: True\n"
    assert any("assigns tree.live" in v for v in seam_violations(sources))


def test_planted_setattr_fails() -> None:
    sources = production()
    sources[APP_TASKS] += "\n\ndef bad(tree, n):\n    setattr(tree, 'live', 1)\n    setattr(tree, n, 1)\n"
    found = seam_violations(sources)
    assert sum("setattr" in v for v in found) == 2


def test_planted_dict_write_fails() -> None:
    sources = production()
    sources[APP_TASKS] += "\n\ndef bad(tree):\n    tree.__dict__['live'] = 1\n"
    assert any("__dict__" in v for v in seam_violations(sources))


def test_planted_subclass_fails() -> None:
    sources = production()
    sources[SESSION_CMD] += "\n\nclass LiveTree(Tree):\n    pass\n"
    assert any("subclasses Tree" in v for v in seam_violations(sources))


def test_planted_other_def_live_fails() -> None:
    sources = production()
    sources[APP_TASKS] += "\n\ndef live():\n    return True\n"
    assert any("defines live" in v for v in seam_violations(sources))


def test_planted_config_field_fails() -> None:  # mutant M36
    sources = _planted(
        SESSION_CMD,
        "    drain_s: float = 0.5\n",
        "    drain_s: float = 0.5\n    live_for_tests: bool = False\n",
    )
    assert any("SessionConfig.live_for_tests" in v for v in seam_violations(sources))


def test_planted_armed_lambda_fails() -> None:  # mutant M50
    source = wiring_source().replace("armed=tree.live,", "armed=lambda: True,")
    assert any("LiveConfirm keywords" in v for v in wiring_violations(source))


def test_planted_dropped_live_fails() -> None:  # mutant M35
    source = wiring_source().replace(", live=tree.live,", ",")
    assert any("build_session keywords" in v for v in wiring_violations(source))


def test_planted_must_only_fails() -> None:  # mutant M28
    source = wiring_source().replace("tier=pop_up_tier,", "tier=must_only,")
    assert any("LiveConfirm keywords" in v for v in wiring_violations(source))


def test_planted_missing_unregister_fails() -> None:
    source = wiring_source().replace("self.switch.unregister_queue(self._queue)", "pass")
    assert any("unregistered in a finally" in v for v in wiring_violations(source))


def test_planted_voice_route_fails() -> None:  # mutant M27
    sources = _planted(
        SESSION_CMD,
        "            self.voice.listen(message)",
        "            self.tasks.on_confirm(message)\n            self.voice.listen(message)",
    )
    assert any("outside the confirm branch" in v for v in route_violations(sources))


def test_planted_voice_import_fails() -> None:
    sources = production()
    sources["app/voice.py"] += "\nfrom hc.app.prompter import AppPrompter\n"
    assert any("voice imports" in v for v in route_violations(sources))


def test_planted_panel_answer_elsewhere_fails() -> None:
    sources = production()
    sources[APP_TASKS] += "\n\ndef bad():\n    return PanelAnswer.YES, PanelAnswer('yes')\n"
    found = route_violations(sources)
    assert any("produces PanelAnswer.YES" in v for v in found) and any(
        "builds a PanelAnswer" in v for v in found
    )


def test_planted_file_open_fails() -> None:
    sources = production()
    sources["app/prompter.py"] += "\n\ndef bad():\n    return open('/dev/tty')\n"
    assert any("opens a file" in v for v in route_violations(sources))


def test_planted_missing_scope_registration_fails() -> None:  # F185 merge: the scope must cancel the cards
    source = wiring_source().replace("ctx.scope.register_queue(queue, self._err)", "pass")
    assert any("registered (switch and scope)" in v for v in wiring_violations(source))


def test_planted_close_outside_finally_fails() -> None:
    source = wiring_source().replace("        ctx.close_card()\n", "")
    assert any("finally" in v for v in wiring_violations(source))
