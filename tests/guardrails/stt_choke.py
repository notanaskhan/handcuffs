"""Guardrail (F095 section 7): `hc.audio.stt.transcribe_utterance` is the one way to an STT adapter, so its
on-device, mismatch and Private-mode checks can't be skipped.

Under brain/hc and bench/, every load of an attribute named `transcribe` (a call, or an alias such as
`t = provider.transcribe`) and every `getattr(<receiver>, "transcribe"...)` must be on ALLOWED as
(file, enclosing function, receiver source text), each with its reason. A pair on ALLOWED that no longer
occurs is reported too. Known limits (as the other AST guardrails): computed attribute names and aliasing
through containers are not traced; review catches those.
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
# checks. A load of either name on any receiver but `self` (a call, an alias, or a getattr with the string)
# is refused anywhere under brain/hc and bench/. `self._send` in an unrelated class stays allowed: it is that
# class's own method, and another object's adapter can only be reached through a receiver other than `self`.
PRIVATE = frozenset({"_call", "_send"})
PRIVATE_FIX = "Fix: reach an STT adapter only through hc.audio.stt.transcribe_utterance"


def _private_hits(tree: ast.AST) -> list[tuple[int, str]]:
    out = []
    for node in ast.walk(tree):
        if _private_load(node) or _private_getattr(node):
            out.append((getattr(node, "lineno", 0), ast.unparse(node)))
    return out


def _private_load(node: ast.AST) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr in PRIVATE and isinstance(node.ctx, ast.Load)
            and not (isinstance(node.value, ast.Name) and node.value.id == "self"))  # fmt: skip


def _private_getattr(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
            and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in PRIVATE)  # fmt: skip


def private_violations(root: Path) -> list[str]:
    files = sorted((root / "brain/hc").rglob("*.py")) + sorted((root / "bench").rglob("*.py"))
    out = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        for line, text in _private_hits(ast.parse(path.read_text(encoding="utf-8"), filename=rel)):
            out.append(f"{rel}:{line}: {text} reaches a private adapter method. {PRIVATE_FIX}")
    return out
