"""Guardrail (F095 section 7): `hc.audio.stt.transcribe_utterance` is the one way to an STT adapter, so its
on-device, mismatch and Private-mode checks can't be skipped.

Under brain/hc and bench/, every load of an attribute named `transcribe` (a call, or an alias such as
`t = provider.transcribe`) and every `getattr(<receiver>, "transcribe"...)` must be on ALLOWED as
(file, enclosing function, receiver source text), each with its reason. A pair on ALLOWED that no longer
occurs is reported too. `private_violations` covers the adapter's private methods and the names as strings.

Known limits: these checks are tripwires, not a sandbox. Computed names (string concatenation, `chr`),
aliasing through containers and code loaded at runtime are not traced; review catches those. The real
boundary is `Router.stt()`'s sealed `SpeechRoute` (the only way to the adapter; `provider_for("stt")` never
hands it out) plus `transcribe_utterance`'s on-device, mismatch and Private-mode checks.
"""

import ast
from pathlib import Path

type Site = tuple[str, str, str]  # (file, enclosing function or "<module>", receiver source)

ATTR = "transcribe"
ALLOWED: dict[Site, str] = {
    ("brain/hc/audio/stt.py", "transcribe_utterance", "provider"): "the choke point (refusals first)",
}
FIX = "Fix: call hc.audio.stt.transcribe_utterance with the Router's SpeechRoute, or add an entry here"


def _receiver(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute) and node.attr == ATTR and isinstance(node.ctx, ast.Load):
        return ast.unparse(node.value)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
            and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == ATTR):  # fmt: skip
        return ast.unparse(node.args[0])
    return None


def _walk(node: ast.AST, func: str, rel: str, out: list[tuple[Site, int]]) -> None:
    for child in ast.iter_child_nodes(node):
        inner = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else func
        receiver = _receiver(child)
        if receiver is not None:
            out.append(((rel, func, receiver), getattr(child, "lineno", 0)))
        _walk(child, inner, rel, out)


def found(root: Path) -> list[tuple[Site, int]]:
    out: list[tuple[Site, int]] = []
    files = sorted((root / "brain/hc").rglob("*.py")) + sorted((root / "bench").rglob("*.py"))
    for path in files:
        rel = path.relative_to(root).as_posix()
        _walk(ast.parse(path.read_text(encoding="utf-8"), filename=rel), "<module>", rel, out)
    return out


def violations(root: Path) -> list[str]:
    return [f"{site[0]}:{line}: {site[2]}.{ATTR} in {site[1]} outside transcribe_utterance. {FIX}"
            for site, line in found(root) if site not in ALLOWED]  # fmt: skip


def stale(root: Path) -> list[str]:
    seen = {site for site, _ in found(root)}
    return [f"{rel}: allowlisted {receiver}.{ATTR} in {func} no longer occurs; remove it from ALLOWED"
            for rel, func, receiver in ALLOWED if (rel, func, receiver) not in seen]  # fmt: skip


# Security review MEDIUM: an STT adapter's private methods (`_call`, `_send`) skip transcribe_utterance's
# checks. Under brain/hc and bench/ these are refused:
# - a load of either name on any receiver but a method's own `self` (a call or an alias). `self` is exempt
#   only when it is the first parameter of a function defined directly in a class body and is never rebound
#   in that function (re-check LOW: `self = router.stt().provider`);
# - any string constant "_call", "_send" or "transcribe" (re-check LOW: `getattr(p, "_call")`,
#   `operator.attrgetter("_call")`, `operator.methodcaller("transcribe", req)`,
#   `x.__getattribute__("_call")`). None is allowed today.
PRIVATE = frozenset({"_call", "_send"})
NAMED = PRIVATE | {ATTR}
PRIVATE_FIX = "Fix: reach an STT adapter only through hc.audio.stt.transcribe_utterance"


def _own_selfs(tree: ast.AST) -> set[int]:
    """ids of `self` Name nodes that are a method's own, never rebound first parameter."""
    own: set[int] = set()
    for cls in ast.walk(tree):
        if not isinstance(cls, ast.ClassDef):
            continue
        for func in cls.body:
            if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            params = func.args.posonlyargs + func.args.args
            if not params or params[0].arg != "self":
                continue
            names = [n for n in ast.walk(func) if isinstance(n, ast.Name) and n.id == "self"]
            selfs = [a for a in ast.walk(func) if isinstance(a, ast.arg) and a.arg == "self"]
            if len(selfs) == 1 and all(isinstance(n.ctx, ast.Load) for n in names):
                own.update(id(n) for n in names)
    return own


def _private_hits(tree: ast.AST) -> list[tuple[int, str]]:
    own = _own_selfs(tree)
    out = []
    for node in ast.walk(tree):
        if _private_load(node, own) or (isinstance(node, ast.Constant) and node.value in NAMED):
            out.append((getattr(node, "lineno", 0), ast.unparse(node)))
    return out


def _private_load(node: ast.AST, own: set[int]) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr in PRIVATE and isinstance(node.ctx, ast.Load)
            and id(node.value) not in own)  # fmt: skip


def private_violations(root: Path) -> list[str]:
    files = sorted((root / "brain/hc").rglob("*.py")) + sorted((root / "bench").rglob("*.py"))
    out = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        for line, text in _private_hits(ast.parse(path.read_text(encoding="utf-8"), filename=rel)):
            out.append(f"{rel}:{line}: {text} reaches a private adapter method by name. {PRIVATE_FIX}")
    return out
