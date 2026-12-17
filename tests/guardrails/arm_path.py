"""F136 guardrails: a new message type must not open an act path (docs/sprints/F136.md § 5 and Rev 2 item 8).

Each check takes the brain/hc root (or a planted copy) and returns problems, each with fix-it text.
- `ArmResult` is named only by its definition, the Router and the exchange.
- `Arm(` / `Disarm(` messages are built only by the exchange.
- The exchange imports and names nothing from the act side (gate, dispatcher, session, tickets).
- Nothing calls `ArmExchange.request` yet (F036 adds the one call site here).
- `ArmOutcome(True, None)` is written exactly once, in ArmExchange._wait; every other `ArmOutcome(...)` passes
  the literal False; no copy/replace/setattr in any module that names ArmOutcome or imports hc.session.arming
  (F036, F136 security review d).
- F036: the one `request` call site is hc/session/live_arm.py `_arm` (called only by `arm_live`).
"""

import ast
from pathlib import Path

from guardrails.action_ast import name_of, scope_key, scopes

EXCHANGE = "session/arming.py"
ARMED_SITE = (EXCHANGE, "ArmExchange._wait")
RESULT_NAMERS = frozenset({"wire/codec.py", "session/router.py", EXCHANGE})
# F036's one call site: (module, scope), after the typed phrase and TapWatch.refusal().
REQUEST_CALLERS: frozenset[tuple[str, str]] = frozenset({("session/live_arm.py", "_arm")})
BANNED_IMPORTS = ("hc.act", "hc.safety", "hc.lang", "hc.decide", "hc.session.session", "hc.session.confirm")
BANNED_NAMES = frozenset({"submit", "submit_confirmed", "dispatch", "_armed", "issue", "Dispatcher",
                          "Session", "GateContext", "Mode"})  # fmt: skip
COPIERS = frozenset({"replace", "copy", "deepcopy", "__setattr__", "__new__", "_replace", "model_copy",
                     "setattr", "evolve"})  # fmt: skip
FIX_BUILD = (
    "Fix: build arm/disarm only in ArmExchange (ArmExchange.disarm_message), hc/session/arming.py (F136)"
)
FIX_RESULT = (
    "Fix: an arm_result goes Router -> ArmExchange.deliver only; it never reaches the act side (F136)"
)
FIX_OUTCOME = "Fix: only ArmExchange._wait may build ArmOutcome(True, None); elsewhere pass the literal False"


def _modules(root: Path) -> list[tuple[str, ast.AST]]:
    return [(p.relative_to(root).as_posix(), ast.parse(p.read_text(encoding="utf-8")))
            for p in sorted(root.rglob("*.py"))]  # fmt: skip


def _calls(tree: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call)]


def _names(tree: ast.AST) -> set[str]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.asname or node.name.rsplit(".", 1)[-1])
            found.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier():
            found.add(node.value)  # getattr(x, "ArmResult") and friends
    return found


def result_namers(root: Path) -> list[str]:
    return [f"{rel} names ArmResult. {FIX_RESULT}"
            for rel, tree in _modules(root)
            if rel not in RESULT_NAMERS and "ArmResult" in _names(tree)]  # fmt: skip


def message_builders(root: Path) -> list[str]:
    out = []
    for rel, tree in _modules(root):
        for call in _calls(tree):
            if name_of(call.func) in ("Arm", "Disarm") and rel != EXCHANGE:
                out.append(f"{rel}:{call.lineno} builds an {name_of(call.func)} message. {FIX_BUILD}")
    return out


def exchange_isolation(root: Path) -> list[str]:
    path = root / EXCHANGE
    if not path.is_file():
        return [f"{EXCHANGE} is missing (F136)"]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        out += [f"{EXCHANGE} imports {m}: the exchange stays off the act side. {FIX_RESULT}"
                for m in modules if any(m == b or m.startswith(b + ".") for b in BANNED_IMPORTS)]  # fmt: skip
    out += [f"{EXCHANGE} names {n}. {FIX_RESULT}" for n in sorted(_names(tree) & BANNED_NAMES)]
    return out


def request_callers(root: Path) -> list[str]:
    out = []
    for rel, tree in _modules(root):
        if rel == EXCHANGE or not ({"ArmExchange", "arming"} & _names(tree)):
            continue
        where = scopes(tree)
        for node in ast.walk(tree):
            hit = isinstance(node, ast.Attribute) and node.attr == "request"
            hit = hit or (isinstance(node, ast.Constant) and node.value == "request")
            if hit and (rel, scope_key(*where.get(id(node), (None, None)))) not in REQUEST_CALLERS:
                out.append(
                    f"{rel}:{getattr(node, 'lineno', 0)} reaches ArmExchange.request: nothing arms before "
                    "F036. Fix: F036 adds its call site to REQUEST_CALLERS in tests/guardrails/arm_path.py"
                )
    return out


def _armed_arg(call: ast.Call) -> ast.AST | None:
    if call.args:
        return call.args[0]
    return next((k.value for k in call.keywords if k.arg == "armed"), None)


def _imports_arming(tree: ast.AST) -> bool:
    """F036 (F136 security review d): any module importing hc.session.arming (any form) gets the copier
    check."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name == "hc.session.arming" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.module == "hc.session.arming":
            return True
        if (isinstance(node, ast.ImportFrom) and node.module == "hc.session"
                and any(a.name == "arming" for a in node.names)):  # fmt: skip
            return True
    return False


def outcome_sites(root: Path) -> list[str]:
    out, armed = [], []
    for rel, tree in _modules(root):
        where = scopes(tree)
        names = _names(tree)
        for call in _calls(tree):
            func = name_of(call.func)
            if func == "ArmOutcome":
                arg = _armed_arg(call)
                starred = any(isinstance(a, ast.Starred) for a in call.args) or any(
                    k.arg is None for k in call.keywords
                )
                if not starred and isinstance(arg, ast.Constant) and arg.value is False:
                    continue
                if not starred and isinstance(arg, ast.Constant) and arg.value is True:
                    armed.append((rel, scope_key(*where[id(call)]), call.lineno))
                    continue
                out.append(f"{rel}:{call.lineno} builds ArmOutcome with a computed flag. {FIX_OUTCOME}")
            elif func in COPIERS and ("ArmOutcome" in names or _imports_arming(tree)):
                out.append(
                    f"{rel}:{call.lineno} calls {func}( in a module that names ArmOutcome or imports "
                    f"hc.session.arming. {FIX_OUTCOME}"
                )
    sites = [(rel, scope) for rel, scope, _ in armed]
    if sites != [ARMED_SITE]:
        out.append(
            f"ArmOutcome(True, ...) must appear exactly once, in {ARMED_SITE}; found {armed}. {FIX_OUTCOME}"
        )
    return out


ARM_INNER = ("session/live_arm.py", "_arm")
ARM_OUTER = ("session/live_arm.py", "arm_live")


def inner_callers(root: Path) -> list[str]:
    """Evaluator LOW: `_arm` (the one request site) is reached only through `arm_live` (span, tap check)."""
    out = []
    for rel, tree in _modules(root):
        where = scopes(tree)
        for node in ast.walk(tree):
            named = (isinstance(node, ast.Name) and node.id == "_arm") or (
                isinstance(node, ast.Attribute) and node.attr == "_arm") or (
                isinstance(node, ast.alias) and node.name == "_arm")  # fmt: skip
            if not named:
                continue
            site = (rel, scope_key(*where.get(id(node), (None, None))))
            if site != ARM_OUTER:
                out.append(f"{rel}:{getattr(node, 'lineno', 0)} reaches _arm outside arm_live. Fix: call "
                           "hc.session.live_arm.arm_live, the one entry (F036)")  # fmt: skip
    return out


def all_problems(root: Path) -> list[str]:
    return (result_namers(root) + message_builders(root) + exchange_isolation(root) + request_callers(root)
            + outcome_sites(root) + inner_callers(root))  # fmt: skip
