"""Small AST helpers shared by the action-path guardrail modules (F048)."""

import ast


def scopes(tree: ast.AST) -> dict[int, tuple[str | None, str | None]]:
    """id(node) -> (enclosing class, outermost enclosing function in that class) for every node."""
    out: dict[int, tuple[str | None, str | None]] = {}

    def walk(node: ast.AST, cls: str | None, func: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            c, f = cls, func
            if isinstance(child, ast.ClassDef):
                c, f = child.name, None
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                f = child.name if func is None else func
            out[id(child)] = (c, f)
            walk(child, c, f)

    walk(tree, None, None)
    return out


def scope_key(cls: str | None, func: str | None) -> str:
    if func is not None:
        return f"{cls}.{func}" if cls else func
    return f"<class {cls}>" if cls else "<module>"


def name_of(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def dotted(node: ast.AST) -> str:
    """`a.b.c` for a Name/Attribute chain; a computed base shows as `?`."""
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else "?"


def literal(node: ast.AST) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None
