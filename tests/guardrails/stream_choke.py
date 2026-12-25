"""Guardrail (F089 rev 2 item 3, security review LOW 3): `stream_turn` is the one way to a provider's stream,
so its vision check (images need a verdict bound to the job, provider, model and route) can't be skipped.

Under brain/hc and bench/, every load of an attribute named `stream` (a call, or an alias such as
`s = provider.stream`) and every `getattr(<receiver>, "stream"...)` must be on ALLOWED as
(file, enclosing function, receiver source text), each with its reason. Pinning the function means an
allowlisted receiver name in another function of the same file is still refused. A pair on ALLOWED that no
longer occurs is reported too, so the list can't go stale. Known limits (as the other AST guardrails):
computed attribute names and aliasing through containers are not traced; review catches those.
"""

import ast
from pathlib import Path

type Site = tuple[str, str, str]  # (file, enclosing function or "<module>", receiver source)

ALLOWED: dict[Site, str] = {
    ("brain/hc/providers/run.py", "stream_turn", "provider"): "the choke point (vision check first)",
    ("brain/hc/providers/anthropic.py", "stream", "self._core"): "the adapter's HTTP core, via stream()",
    ("brain/hc/providers/openai_compat.py", "stream", "self._core"): "the adapter's HTTP core, via stream()",
    ("brain/hc/providers/gemini.py", "stream", "self._core.at(url)"): "the HTTP core at its per-model path",
    ("brain/hc/providers/http_stream.py", "_send", "client"): "the httpx request inside the HTTP core",
    ("brain/hc/providers/anthropic_cu.py", "step_stream", "self._core"): "Release 2: the computer-use "
    "adapter's streamed reply on the HTTP core (its own CuProvider interface, as `step`)",
    ("brain/hc/providers/base.py", "check_provider", "provider"): "getattr only tests that stream() exists",
    (
        "bench/launchbench/rows_warm.py",
        "_first_chunk",
        "provider",
    ): "F139 launch bench (F090 rows): text-only "
    "requests, never images; it times raw TTFT without stream_turn's task hop",
}
FIX = "Fix: call hc.providers.run.stream_turn (pass image_support and job for images), or add an entry here"


def _receiver(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute) and node.attr == "stream" and isinstance(node.ctx, ast.Load):
        return ast.unparse(node.value)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr"
            and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == "stream"):  # fmt: skip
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
    """Every stream attribute load or getattr under brain/hc and bench/, with its line."""
    out: list[tuple[Site, int]] = []
    files = sorted((root / "brain/hc").rglob("*.py")) + sorted((root / "bench").rglob("*.py"))
    for path in files:
        rel = path.relative_to(root).as_posix()
        _walk(ast.parse(path.read_text(encoding="utf-8"), filename=rel), "<module>", rel, out)
    return out


def violations(root: Path) -> list[str]:
    return [f"{site[0]}:{line}: {site[2]}.stream in {site[1]} outside stream_turn. {FIX}"
            for site, line in found(root) if site not in ALLOWED]  # fmt: skip


def stale(root: Path) -> list[str]:
    seen = {site for site, _ in found(root)}
    return [f"{rel}: allowlisted {receiver}.stream in {func} no longer occurs; remove it from ALLOWED"
            for rel, func, receiver in ALLOWED if (rel, func, receiver) not in seen]  # fmt: skip
