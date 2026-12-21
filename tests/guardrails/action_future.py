"""The planned action paths (F048, split out of `action_paths`): `FUTURE` lists each path that is planned but
not built yet, with the files plan.md reserves for it. `future_violations` fails as soon as a reserved file
appears, or the path's feature passes, while it is still listed here."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FuturePath:
    name: str
    feature: str | None  # None: no feature yet (proposed in docs/sprints/F048.md)
    reserved: tuple[str, ...]  # repo-relative files where plan.md puts the path
    what: str


FUTURE = (
    FuturePath("instant", "F091", ("brain/hc/instant/__init__.py", "brain/hc/instant/matcher.py"),
               "local matcher -> Action -> same gate (plan.md 5.5)"),
    FuturePath("harness", "F099", ("bench/harness.py",), "the benchmark harness driving sessions"),
    FuturePath("mcp", "F133", ("brain/hc/server/mcp.py", "brain/hc/mcp/__init__.py"),
               "MCP tool calls, each through the gate with its own agent id"),
    FuturePath("replay", None, ("brain/hc/session/replay.py",), "replaying recorded actions"),
    FuturePath("multi_agent", "F123", ("brain/hc/session/coordinator.py",),
               "a second agent acting (also: any agent id other than agt_cli, scanned)"),
)  # fmt: skip


def future_violations(repo: Path, features: list[dict[str, object]]) -> list[str]:
    """A FUTURE path that appeared (a reserved file exists) or whose feature passes while still listed."""
    passing = {f.get("id") for f in features if f.get("passes") is True}
    found: list[str] = []
    for path in FUTURE:
        fix = (f"Fix: move `{path.name}` from FUTURE (tests/guardrails/action_future.py) to PATHS in "
               "tests/guardrails/action_paths.py and add a runtime driver "
               "(docs/sprints/F048.md)")  # fmt: skip
        for rel in path.reserved:
            if (repo / rel).exists():
                found.append(f"{rel}: the {path.name} path ({path.feature or 'no feature'}) appeared. {fix}")
        if path.feature is not None and path.feature in passing:
            found.append(
                f"docs/features.json: {path.feature} passes but `{path.name}` is still FUTURE. {fix}"
            )
    return found
