"""Acts built without naming Act, and the resolver the gate reads (F048 Rev 4, items 2 and 4).

- `check_codec(module, tree)`: outside hc/wire, no `codec._*` attribute (through any import of
  hc.wire.codec), and no import of a private name from hc.wire.*. `validate_json`, `validate_python`,
  `model_validate` and `model_validate_json` called on a codec or wire name (a wire module alias, or a
  name imported from hc.wire.*) are allowed only at VALIDATE_SITES. A wire model can be validated into an
  act without the name `Act` ever appearing.
- `check_resolver(module, tree)`: `<x>.resolver.load(` is called only in `Session.begin_turn`, so the table
  the gate resolves refs against is the observed one.
"""

import ast

from guardrails.action_ast import dotted, name_of, scope_key, scopes
from guardrails.action_paths import RESOLVER_LOAD, VALIDATE_SITES

WIRE = "hc.wire"
VALIDATORS = frozenset({"validate_json", "validate_python", "model_validate", "model_validate_json"})
FIX = "Fix: build acts only through the dispatcher's ticket chain (tests/guardrails/action_paths.py, F048)"


def _wire_names(tree: ast.AST) -> tuple[set[str], set[str]]:
    """(dotted names bound to hc.wire modules, names imported from hc.wire.*)."""
    modules, names = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == WIRE or alias.name.startswith(WIRE + "."):
                    modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                if node.module == "hc" and alias.name == "wire":
                    modules.add(alias.asname or "wire")
                elif node.module == WIRE or node.module.startswith(WIRE + "."):
                    bound = alias.asname or alias.name
                    (modules if node.module == WIRE else names).add(bound)
                    names.add(bound)
    return modules, names


def _rooted(chain: str, roots: set[str]) -> bool:
    return any(chain == r or chain.startswith(r + ".") for r in roots)


def check_codec(module: str, tree: ast.AST) -> list[str]:
    if module.startswith("brain/hc/wire/"):
        return []
    where, out = scopes(tree), []
    modules, names = _wire_names(tree)
    for node in ast.walk(tree):
        scope = scope_key(*where.get(id(node), (None, None)))
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(WIRE):
            private = [a.name for a in node.names if a.name.startswith("_")]
            if private:
                out.append(f"{module}:{line}: {scope} imports {', '.join(private)} from {node.module}: wire "
                           f"internals stay in hc/wire. {FIX}")  # fmt: skip
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.startswith("__"):
            base = dotted(node.value)
            if base in modules or base.startswith(WIRE + ".") or base.split(".")[0] in names:
                out.append(f"{module}:{line}: {scope} reaches `{dotted(node)}`: wire internals stay in "
                           f"hc/wire. {FIX}")  # fmt: skip
        if (
            isinstance(node, ast.Call)
            and name_of(node.func) in VALIDATORS
            and isinstance(node.func, ast.Attribute)
        ):
            receiver = dotted(node.func.value)
            on_wire = _rooted(receiver, modules) or receiver.split(".")[0] in names
            if on_wire and (module, scope) not in VALIDATE_SITES:
                out.append(f"{module}:{line}: {scope} calls `{dotted(node.func)}`: validating a wire model "
                           f"can build an act without naming Act. {FIX}: VALIDATE_SITES with a "
                           "reason")  # fmt: skip
    return out


def check_resolver(module: str, tree: ast.AST) -> list[str]:
    where, out = scopes(tree), []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "load"
            and dotted(node.value).endswith("resolver")
        ):
            scope = scope_key(*where.get(id(node), (None, None)))
            if (module, scope) != RESOLVER_LOAD:
                out.append(f"{module}:{node.lineno}: {scope} uses `{dotted(node)}`: only Session.begin_turn "
                           "loads "
                           "the table the gate reads. Fix: go through Session.begin_turn "
                           "(tests/guardrails/action_paths.py, F048)")  # fmt: skip
    return out
