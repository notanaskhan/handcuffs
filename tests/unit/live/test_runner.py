"""Live harness: the run loop end to end on fakes (FakeEnv answers setup, checks, logs and screenshots; a fake
launcher stands in for hc). Nothing is started, captured or posted."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from unit.live.support import FakeEnv, Result, fail

from hclive import report, setup_steps  # isort: skip
from hclive.budget import Budget  # isort: skip
from hclive.record import load_all  # isort: skip
from hclive.runner import Context, run_all, run_one  # isort: skip
from hclive.scenario import Scenario, Step  # isort: skip

PNG = b"\x89PNG fake"
SCENARIO = Scenario(
    id="l1-open-calculator",
    level=1,
    task="Open Calculator",
    app="com.apple.finder",
    setup=(Step("quit_app", {"bundle_id": "com.apple.calculator"}),),
    checks=(Step("frontmost_app", {"bundle_id": "com.apple.calculator"}),),
    timeout_s=30,
)


@dataclass
class World:
    """The fake VM: the front app, the log files, and what each kind of command answers."""

    front: str = "com.apple.calculator"
    logs: dict[str, bytes] = field(default_factory=dict)
    setup_fails: bool = False

    def handler(self, argv: list[str], stdin: str) -> Result | str | None:
        if argv[0] == "/bin/sh":
            return "/Users/vm"
        if argv[0] == "/usr/bin/find":
            return "\n".join(f"{len(v)} /Users/vm/Library/Logs/handcuffs/{k}" for k, v in self.logs.items())
        if argv[0] == "/usr/bin/tail":
            start = int(argv[2].lstrip("+")) - 1
            return self.logs[argv[3].rsplit("/", 1)[-1]][start:].decode()
        if argv[0] == "/usr/sbin/screencapture":
            return ""
        if argv[:2] == ["/bin/cat", "/tmp/hclive-shot.png"]:
            return Result(0, PNG)
        if "quit" in stdin:
            return fail("can't quit") if self.setup_fails else ""
        if "is running" in stdin:
            return "false"
        if "frontmost" in stdin:
            return f"{self.front}\nWindow"
        return None

    def log(self, *rows: dict[str, Any]) -> None:
        for name, kind in (("timing-20261223.jsonl", "span"), ("steps-20261223.jsonl", "kind")):
            add = b"".join(json.dumps({"agent": "agt_cli", **r}).encode() + b"\n" for r in rows if kind in r)
            self.logs[name] = self.logs.get(name, b"") + add


@dataclass
class FakeRunning:
    world: World
    polls_until_exit: int
    code: int = 0
    rows: Sequence[dict[str, Any]] = ()
    stopped: bool = False

    def poll(self) -> int | None:
        if self.stopped:
            return 130
        if self.polls_until_exit == 1:
            self.world.log(*self.rows)
        self.polls_until_exit -= 1
        return self.code if self.polls_until_exit < 0 else None

    def stop(self) -> None:
        self.stopped = True

    def wait(self, timeout: float) -> int | None:
        return 130 if self.stopped else self.code

    def output(self) -> tuple[str, str]:
        return "hc run · Live (armed)\nresult: done\n", ""


@dataclass
class FakeLauncher:
    world: World
    runs: list[FakeRunning]
    argvs: list[list[str]] = field(default_factory=list)

    def start(self, argv: Sequence[str], run_dir: str) -> FakeRunning:
        self.argvs.append(list(argv))
        return self.runs.pop(0)


GOOD_ROWS = (
    {"span": "transport", "ms": 3, "ts_ns": 1_000_000_000},
    {"span": "dispatch", "ms": 40, "ts_ns": 2_500_000_000},
    {
        "span": "cost",
        "ms": 0,
        "in_tokens": 2000,
        "out_tokens": 200,
        "cost_musd": 120000,
        "ts_ns": 2_000_000_000,
    },
    {"kind": "step", "step": 1, "verb": "launch", "status": "verified", "ts_ns": 2_600_000_000},
    {"kind": "end", "end": "done", "ts_ns": 3_000_000_000},
)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup_steps, "_sleep", [lambda _s: None])


def ctx_for(
    world: World, runs: list[FakeRunning], tmp_path: Path, budget: Budget | None = None, **kw: Any
) -> tuple[Context, FakeLauncher]:
    clock = Clock()
    launcher = FakeLauncher(world, runs)
    ctx = Context(
        env=FakeEnv(world.handler),
        launcher=launcher,
        budget=budget or Budget(25.0),
        results=tmp_path,
        clock=clock,
        sleep=clock.sleep,
        say=lambda _l: None,
        **kw,
    )
    return ctx, launcher


def test_a_passing_run_records_everything(tmp_path: Path) -> None:
    world = World()
    ctx, launcher = ctx_for(world, [FakeRunning(world, 3, rows=GOOD_ROWS)], tmp_path)
    rec = run_one(ctx, SCENARIO, 1, tmp_path / "s" / "01")
    assert launcher.argvs == [
        [
            "uv",
            "run",
            "--locked",
            "hc",
            "run",
            "Open Calculator",
            "--app",
            "com.apple.finder",
            "--live",
            "--harness-confirm",
        ]
    ]
    assert rec.passed and rec.cause is None and rec.exit_code == 0
    assert (rec.cost_usd, rec.in_tokens, rec.out_tokens) == (0.12, 2000, 200)
    assert rec.first_action_ms == 1500.0
    assert [s["kind"] for s in rec.steps] == ["step", "end"] and rec.spans["cost"]["n"] == 1
    assert rec.screenshots and (tmp_path / "s" / "01" / rec.screenshots[0]).read_bytes() == PNG
    assert rec.setup == [{"step": "quit_app", "ok": True, "detail": ""}]
    saved = json.loads((tmp_path / "s" / "01" / "record.json").read_text())
    assert saved["passed"] is True and saved["checks"][0]["status"] == "pass"
    assert ctx.budget.spent_usd == 0.12


def test_wrong_end_state_is_classified(tmp_path: Path) -> None:
    world = World(front="com.apple.finder")
    ctx, _ = ctx_for(world, [FakeRunning(world, 2, rows=GOOD_ROWS)], tmp_path)
    rec = run_one(ctx, SCENARIO, 1, tmp_path / "r")
    assert not rec.passed and rec.cause == "perception"


def test_setup_failure_never_starts_hc(tmp_path: Path) -> None:
    world = World(setup_fails=True)
    ctx, launcher = ctx_for(world, [FakeRunning(world, 1)], tmp_path)
    rec = run_one(ctx, SCENARIO, 1, tmp_path / "r")
    assert launcher.argvs == [] and rec.cause == "environment" and rec.checks == []


def test_reset_hook_runs_first_and_can_fail(tmp_path: Path) -> None:
    world = World()
    seen: list[list[str]] = []

    def hook(argv: Sequence[str]) -> int:
        seen.append(list(argv))
        return 1

    ctx, launcher = ctx_for(
        world, [FakeRunning(world, 1)], tmp_path, reset_hook=("restore", "clean"), hook=hook
    )
    rec = run_one(ctx, SCENARIO, 1, tmp_path / "r")
    assert seen == [["restore", "clean"]] and launcher.argvs == [] and rec.cause == "environment"


def test_timeout_stops_hc(tmp_path: Path) -> None:
    world = World()
    running = FakeRunning(world, 10_000)
    ctx, _ = ctx_for(world, [running], tmp_path)
    rec = run_one(ctx, SCENARIO, 1, tmp_path / "r")
    assert running.stopped and rec.timed_out and rec.cause == "timing" and not rec.passed


def test_budget_stops_a_run_mid_way_and_the_session(tmp_path: Path) -> None:
    world = World()
    dear = ({"span": "cost", "in_tokens": 1, "out_tokens": 1, "cost_musd": 2_000_000, "ts_ns": 1},)
    world.log(*dear)  # already in the log when the run starts: it is not part of the run's slice
    running = FakeRunning(world, 10_000)
    ctx, _ = ctx_for(
        world, [running, FakeRunning(world, 1)], tmp_path, budget=Budget(limit_usd=1.5, reserve_usd=0.1)
    )
    first = {"done": False}
    real_poll = running.poll

    def poll() -> int | None:
        if not first["done"]:
            first["done"] = True
            world.log(*dear)  # the run spends $2 against a $1.50 limit
        return real_poll()

    running.poll = poll  # type: ignore[method-assign]
    records, session = run_all(ctx, [SCENARIO], repeat=3)
    assert len(records) == 1 and records[0].budget_stopped and running.stopped
    assert records[0].cause == "environment" and ctx.budget.stopped is not None
    summary = report.summarize(load_all(session), limit_usd=1.5, stopped=ctx.budget.stopped)
    assert summary["spend"]["stopped"] and summary["spend"]["total_usd"] == 2.0


def test_budget_refuses_the_next_run_before_it_starts(tmp_path: Path) -> None:
    world = World()
    runs = [FakeRunning(world, 2, rows=GOOD_ROWS) for _ in range(5)]
    ctx, launcher = ctx_for(world, runs, tmp_path, budget=Budget(limit_usd=0.35, reserve_usd=0.1))
    records, _ = run_all(ctx, [SCENARIO], repeat=5)
    assert len(records) == 2 and len(launcher.argvs) == 2  # 0.12 + 0.12, then 0.24 + 0.12 > 0.35
    assert ctx.budget.spent_usd == 0.24 and "limit" in (ctx.budget.stopped or "")


def test_run_all_interleaves_scenarios(tmp_path: Path) -> None:
    world = World()
    other = Scenario(
        id="l1-b", level=1, task="B", app="com.apple.finder", checks=SCENARIO.checks, timeout_s=30
    )
    runs = [FakeRunning(world, 1, rows=GOOD_ROWS) for _ in range(4)]
    ctx, _ = ctx_for(world, runs, tmp_path)
    records, session = run_all(ctx, [SCENARIO, other], repeat=2)
    assert [(r.scenario, r.attempt) for r in records] == [
        (SCENARIO.id, 1),
        ("l1-b", 1),
        (SCENARIO.id, 2),
        ("l1-b", 2),
    ]
    assert len(load_all(session)) == 4
