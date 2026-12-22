"""F193 § 3.2 row 7 (static): the move never acts on its own and the planner never sees the catalog.

- `Session.retarget_to` is the only writer of `Session.target` after `__init__`, and its one store of `ctx` is
  exactly `replace(self.ctx, allowed_apps=(app,), ui_language=None)` (the new app only, never grown);
- retarget.py calls no submit or dispatch and builds no Action, ticket or act;
- nothing under hc/session calls `release_agent` (D11: only the task's own claims are released);
- hc.prompts never imports the catalog (F191 D15)."""

import ast
from pathlib import Path

HC = Path(__file__).parents[2] / "brain/hc"
ACTING = {"submit", "submit_confirmed", "dispatch", "dispatch_confirmed", "Action", "_act_from_ticket",
          "issue", "message_from_ticket", "deliver"}  # fmt: skip


def _tree(rel: str) -> ast.AST:
    return ast.parse((HC / rel).read_text(encoding="utf-8"))


def _called(tree: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            names.add(
                func.id
                if isinstance(func, ast.Name)
                else func.attr
                if isinstance(func, ast.Attribute)
                else ""
            )
    return names


def test_retarget_never_acts() -> None:
    assert _called(_tree("session/retarget.py")) & ACTING == set()


def test_only_retarget_to_moves_the_target() -> None:
    stores = []
    for path in sorted((HC / "session").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    if any(isinstance(t, ast.Attribute) and t.attr == "target" for t in targets):
                        stores.append((path.name, fn.name))
    assert sorted(set(stores)) == [("session.py", "__init__"), ("session.py", "retarget_to")]


def test_the_retarget_ctx_store_is_pinned() -> None:
    tree = _tree("session/session.py")
    (fn,) = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "retarget_to"]
    stores = [n for n in ast.walk(fn) if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Attribute) and t.attr == "ctx" for t in n.targets)]  # fmt: skip
    assert [ast.unparse(n) for n in stores] == [
        "self.ctx = replace(self.ctx, allowed_apps=(app,), ui_language=None)"
    ]


def test_no_release_agent_in_the_session() -> None:
    found = [
        p.name for p in (HC / "session").rglob("*.py") if "release_agent" in _called(ast.parse(p.read_text()))
    ]
    assert found == []


def test_prompts_never_import_the_catalog() -> None:
    for path in (HC / "prompts").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "hc.core.catalog" not in source and "task_apps" not in source, path.name
