"""Guardrail (F089 rev 2 item 3): `stream_turn` is the one way to a provider's stream, so its vision check
(images need a matching `ImageSupport` verdict) can't be skipped.

Under brain/hc and bench/, every call `<receiver>.stream(...)`, and every `getattr(<receiver>, "stream"...)`,
must be on ALLOWED as (file, receiver source text), each with its reason. A pair on ALLOWED that no longer
occurs is reported too, so the list can't go stale. Known limits (as the other AST guardrails): computed
attribute names and aliasing through containers are not traced; review catches those.
"""

import ast
from pathlib import Path

ALLOWED: dict[tuple[str, str], str] = {
    ("brain/hc/providers/run.py", "provider"): "stream_turn itself: the choke point (vision check first)",
    ("brain/hc/providers/anthropic.py", "self._core"): "the adapter's HTTP core, reached only via stream()",
    (
        "brain/hc/providers/openai_compat.py",
        "self._core",
    ): "the adapter's HTTP core, reached only via stream()",
    ("brain/hc/providers/gemini.py", "self._core.at(url)"): "the adapter's HTTP core at its per-model path",
    ("brain/hc/providers/http_stream.py", "client"): "the httpx request inside the HTTP core",
    ("brain/hc/providers/base.py", "provider"): "check_provider: getattr only tests that stream() exists",
    ("bench/warm_l1.py", "provider"): "F090 L1 micro-bench: text-only requests, never images; it times raw "
    "TTFT without stream_turn's task hop",
}
FIX = "Fix: call hc.providers.run.stream_turn (pass image_support for images), or add an allowlist entry here"


def _receiver(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr == "stream":
        return ast.unparse(func.value)
    if (isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant) and node.args[1].value == "stream"):  # fmt: skip
        return ast.unparse(node.args[0])
    return None


def found(root: Path) -> list[tuple[str, str, int]]:
    """(file, receiver, line) for every stream call or getattr under brain/hc and bench/."""
    out: list[tuple[str, str, int]] = []
    files = sorted((root / "brain/hc").rglob("*.py")) + sorted((root / "bench").rglob("*.py"))
    for path in files:
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                receiver = _receiver(node)
                if receiver is not None:
                    out.append((rel, receiver, node.lineno))
    return out


def violations(root: Path) -> list[str]:
    return [f"{rel}:{line}: {receiver}.stream outside stream_turn. {FIX}"
            for rel, receiver, line in found(root) if (rel, receiver) not in ALLOWED]  # fmt: skip


def stale(root: Path) -> list[str]:
    seen = {(rel, receiver) for rel, receiver, _ in found(root)}
    return [f"{rel}: allowlisted {receiver}.stream no longer occurs; remove it from ALLOWED"
            for rel, receiver in ALLOWED if (rel, receiver) not in seen]  # fmt: skip
