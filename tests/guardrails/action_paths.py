"""The action-path registry (F048, spec S-1, plan.md § 9 and R6): every path that can produce an act.

Each path that exists today is listed in `PATHS`. Its runtime driver (`action_path_drivers.DRIVERS`) runs
it end to end with fakes, and the checker then asserts that each act it produces carries a gate decision
and a valid ticket. Paths that are planned but not built yet are listed in `FUTURE`. Their placeholders
fail as soon as one of their reserved files appears, or their feature passes, while they are still listed
there. The AST scans (`action_path_scan`) fail on any module that produces an act, or calls the dispatcher
or a session entry, without a record here.

Modules are repo-relative paths; scopes are `Class.func`, `func`, `<class X>` or `<module>`. Exact names
only, never patterns. Adding a path:
- move its record from FUTURE to PATHS;
- add a runtime driver;
- register its callers and Action sources.
"""

from dataclasses import dataclass
from pathlib import Path

ROOTS = ("brain/hc", "bench", "tools")  # the scanned trees
SESSION = "brain/hc/session/session.py"
DISPATCHER = "brain/hc/act/dispatcher.py"
RUN_ONCE = "brain/hc/session/run_once.py"
CONFIRM = "brain/hc/session/confirm.py"
FIX = "Fix: register it in tests/guardrails/action_paths.py (docs/sprints/F048.md)"


@dataclass(frozen=True)
class ActionPath:
    name: str
    feature: str
    entry: str  # "module:Class.method", the one function that hands an action to the dispatcher
    dispatcher_call: str  # "dispatch" or "dispatch_confirmed"
    callers: frozenset[str]  # "module:scope" production callers of `entry`
    wired_by: str  # when `callers` is empty: the feature that wires the path into production
    driver: str  # its key in action_path_drivers.DRIVERS

    @property
    def method(self) -> str:
        return self.entry.rsplit(".", 1)[1]


PATHS = (
    ActionPath("planner", "F030", f"{SESSION}:Session.submit", "dispatch",
               frozenset({f"{RUN_ONCE}:_turn"}), "", "planner"),
    ActionPath("confirm_yes", "F043", f"{SESSION}:Session.submit_confirmed", "dispatch_confirmed",
               frozenset(), "F068/F036", "confirm_yes"),
    ActionPath("confirm_now", "F044", f"{SESSION}:Session.submit_confirmed", "dispatch_confirmed",
               frozenset(), "F068/F036", "confirm_now"),
)  # fmt: skip

# Where an Action may be built (`Action(`) or made from a parsed line (`to_action(`): "module:scope" -> names.
SOURCES: dict[str, frozenset[str]] = {
    "brain/hc/lang/actions.py:to_action": frozenset({"Action"}),  # planner: the runtime mints the ids
    f"{RUN_ONCE}:_turn": frozenset({"to_action"}),
}

# Per (module, name): definitions and type checks that are not a path (exemptions are per name, Rev 2 item 1).
DEFINERS: dict[str, frozenset[str]] = {
    DISPATCHER: frozenset({"Act", "ActBody", "_act_from_ticket", "ConfirmedDecision"}),
    "brain/hc/wire/codec.py": frozenset({"Act", "ActBody", "BringForward", "BringForwardBody"}),
    "brain/hc/wire/act.py": frozenset({"ActBody"}),
    SESSION: frozenset({"Dispatcher", "ConfirmedDecision"}),
    "brain/hc/safety/tickets.py": frozenset({"ConfirmedDecision"}),
    "brain/hc/safety/ticket_registry.py": frozenset({"ConfirmedDecision"}),
    CONFIRM: frozenset({"ConfirmedDecision"}),
    "brain/hc/core/action.py": frozenset({"Action"}),
}

# (module, scope, name) -> "<receiver kind>: <why it is not an act path>". For example, a future
# `executor.submit` is "concurrent.futures executor: runs a callable, not an Action", and a singledispatch
# `.dispatch` is "functools.singledispatch: a type-dispatched function, not the Dispatcher".
NOT_PATHS: dict[tuple[str, str, str], str] = {
    (CONFIRM, "ConfirmQueue.confirm", "submit"): "ConfirmQueue.submit: the prompt queue's own intake of a "
    "ConfirmRequest, not Session.submit; it returns an answer, never an act",
}

# Private dispatch attributes and their one owning class (Rev 2 item 1).
PRIVATE: dict[str, tuple[str, str]] = {
    "_ready": (DISPATCHER, "Dispatcher"),
    "_live_ready": (DISPATCHER, "Dispatcher"),
    "_armed": (DISPATCHER, "Dispatcher"),
    "_tickets": (DISPATCHER, "Dispatcher"),
    "_dispatcher": (SESSION, "Session"),
}
# (module, scope, attribute) -> why a same-named attribute of another class is not the dispatcher's.
PRIVATE_ALIASES: dict[tuple[str, str, str], str] = {
    ("brain/hc/safety/tickets.py", "TicketIssuer.issue", "_ready"): "TicketKeys._ready: whether the "
    "session key exists, not Dispatcher._ready",
}
NO_SUBCLASS = frozenset({"Dispatcher", "Session"})

# multi_agent (Rev 2 item 4): the one acting agent is agt_cli. Other agent id literals need a reason here.
AGENT = "agt_cli"
AGENT_ID_EXCEPTIONS: dict[tuple[str, str, str], str] = {
    (SESSION, "Session._lock", "agt_unknown"): "the lock key for a non-Action input, which the dispatcher "
    "denies as bad input; never an acting agent",
    ("bench/warm_l1.py", "<module>", "agt_bench"): "the F090 warm micro-bench tags warm spans with it; it "
    "builds no Action",
}


@dataclass(frozen=True)
class FuturePath:
    name: str
    feature: str | None  # None: no feature yet (proposed in docs/sprints/F048.md)
    reserved: tuple[str, ...]  # repo-relative files where plan.md puts the path
    what: str


FUTURE = (
    FuturePath("instant", "F091", ("brain/hc/instant/__init__.py", "brain/hc/instant/matcher.py"),
               "local matcher -> Action -> same gate (plan.md 5.5)"),
    FuturePath("undo", "F063", ("brain/hc/act/undo.py", "brain/hc/act/journal.py"),
               "undo restores old text through the gate (plan.md 4.5)"),
    FuturePath("bring_forward", "F053",
               ("brain/hc/act/bring_forward.py", "brain/hc/session/bring_forward.py"),
               "a gated focus change with a bring_forward ticket (ADR 0001)"),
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
        fix = (f"Fix: move `{path.name}` from FUTURE to PATHS in tests/guardrails/action_paths.py and add a "
               "runtime driver (docs/sprints/F048.md)")  # fmt: skip
        for rel in path.reserved:
            if (repo / rel).exists():
                found.append(f"{rel}: the {path.name} path ({path.feature or 'no feature'}) appeared. {fix}")
        if path.feature is not None and path.feature in passing:
            found.append(
                f"docs/features.json: {path.feature} passes but `{path.name}` is still FUTURE. {fix}"
            )
    return found
