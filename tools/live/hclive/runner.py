"""The run loop: for each scenario x repeat, within the budget: reset hook, setup steps, start hc, watch it
(timeout, live cost, screenshots), then read its log slice, check the end state, classify, save the record.

Screenshots: hc has no per-step hook yet, so the runner samples the screen every `shot_every_s` while hc runs
(plus one before and one after); with steps at most a few seconds apart that is about one per step. They are
taken with `screencapture -x` in the VM (the harness's terminal needs Screen Recording there)."""

import shlex
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from hclive import checks, logs, setup_steps
from hclive.budget import Budget
from hclive.checks_run import Outcome
from hclive.classify import Facts, classify
from hclive.env import Env
from hclive.launch import Launcher, Running, hc_argv
from hclive.record import Record, save
from hclive.scenario import Scenario

SHOT_TMP = "/tmp/hclive-shot.png"


@dataclass
class Context:
    env: Env
    launcher: Launcher
    budget: Budget
    results: Path
    hc: Sequence[str] = ("uv", "run", "--locked", "hc")
    run_root: str | None = None  # where hc's output files go in the VM (terminal mode); None: results
    reset_hook: Sequence[str] = ()  # host-side command run before every run (e.g. restore the VM snapshot)
    shot_every_s: float = 2.0
    poll_s: float = 0.5
    cost_every_s: float = 2.0
    prices: logs.Prices = field(default_factory=logs.Prices)
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    hook: Callable[[Sequence[str]], int] = field(
        default=lambda argv: subprocess.run(list(argv), check=False, timeout=600).returncode
    )
    say: Callable[[str], None] = print


def screenshot(ctx: Context, folder: Path, n: int) -> str | None:
    taken = ctx.env.run(["/usr/sbin/screencapture", "-x", "-t", "png", SHOT_TMP], timeout=20)
    if not taken.ok:
        return None
    got = ctx.env.run(["/bin/cat", SHOT_TMP], timeout=30)
    if not got.ok or not got.stdout.startswith(b"\x89PNG"):
        return None
    path = folder / f"shot-{n:03d}.png"
    path.write_bytes(got.stdout)
    return path.name


def _setup(ctx: Context, s: Scenario, rec: Record) -> bool:
    if ctx.reset_hook:
        code = ctx.hook(ctx.reset_hook)
        rec.setup.append({"step": "reset_hook", "ok": code == 0, "detail": f"exit {code}"})
        if code != 0:
            return False
    for step in s.setup:
        done = setup_steps.run_step(ctx.env, step.kind, step.params, rec.captured)
        rec.setup.append({"step": step.kind, "ok": done.ok, "detail": done.detail})
        if not done.ok:
            return False
    return True


def _watch(
    ctx: Context,
    s: Scenario,
    running: Running,
    folder: Path,
    logdir: str,
    before: dict[str, int],
    rec: Record,
) -> None:
    start = ctx.clock()
    next_shot, next_cost = start, start + ctx.cost_every_s
    while running.poll() is None:
        now = ctx.clock()
        if now - start > s.timeout_s:
            rec.timed_out = True
            running.stop()
            return
        if now >= next_cost:
            next_cost = now + ctx.cost_every_s
            live = logs.cost(logs.Slice.of(logs.read_since(ctx.env, logdir, before)).spans, ctx.prices)
            if ctx.budget.over(live.usd):
                rec.budget_stopped = True
                running.stop()
                return
        if ctx.shot_every_s > 0 and now >= next_shot:
            next_shot = now + ctx.shot_every_s
            if (name := screenshot(ctx, folder, len(rec.screenshots))) is not None:
                rec.screenshots.append(name)
        ctx.sleep(ctx.poll_s)


def run_one(ctx: Context, s: Scenario, attempt: int, folder: Path) -> Record:
    rec = Record(
        scenario=s.id,
        level=s.level,
        attempt=attempt,
        task=s.render(s.task),
        app=s.app,
        started=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    folder.mkdir(parents=True, exist_ok=True)
    setup_ok = _setup(ctx, s, rec)
    logdir, before = "", {}
    if setup_ok:
        logdir = logs.log_dir(ctx.env)
        before = logs.sizes(ctx.env, logdir)
        run_dir = f"{ctx.run_root}/{folder.parent.name}-{folder.name}" if ctx.run_root else str(folder)
        t0 = ctx.clock()
        try:
            running = ctx.launcher.start(hc_argv(ctx.hc, s.render(s.task), s.app), run_dir)
        except OSError as exc:
            rec.setup.append({"step": "launch", "ok": False, "detail": str(exc)[:300]})
            setup_ok = False
        else:
            _watch(ctx, s, running, folder, logdir, before, rec)
            rec.exit_code = running.wait(30)
            rec.duration_s = round(ctx.clock() - t0, 2)
            rec.stdout, rec.stderr = running.output()
            ctx.sleep(1.0)  # let the last act settle before reading the end state
            if (name := screenshot(ctx, folder, len(rec.screenshots))) is not None:
                rec.screenshots.append(name)
    if setup_ok:
        found = logs.Slice.of(logs.read_since(ctx.env, logdir, before))
        rec.steps, rec.spans = found.steps, logs.span_summary(found.spans)
        rec.first_action_ms = logs.first_action_ms(found)
        spent = logs.cost(found.spans, ctx.prices)
        rec.cost_usd, rec.cost_estimated = spent.usd, spent.estimated
        rec.in_tokens, rec.out_tokens = spent.in_tokens, spent.out_tokens
        for check in s.checks:
            outcome = Outcome(stdout=rec.stdout, steps=tuple(rec.steps))
            got = checks.run_check(ctx.env, check.kind, check.params, rec.captured, outcome)
            rec.checks.append({"kind": got.kind, "status": got.status, "evidence": got.evidence})
    ctx.budget.add(rec.cost_usd)
    statuses = [c["status"] for c in rec.checks]
    rec.passed = (
        setup_ok
        and not rec.timed_out
        and not rec.budget_stopped
        and bool(statuses)
        and all(x == "pass" for x in statuses)
    )
    if not rec.passed:
        cause = classify(
            Facts(
                setup_ok=setup_ok,
                exit_code=rec.exit_code,
                timed_out=rec.timed_out,
                stderr=rec.stderr,
                steps=rec.steps,
                check_status=statuses,
                budget_stopped=rec.budget_stopped,
            )
        )
        rec.cause, rec.why = cause.cause, cause.why
    save(rec, folder)
    return rec


def run_all(ctx: Context, scenarios: Sequence[Scenario], repeat: int) -> tuple[list[Record], Path]:
    """Each scenario `repeat` times in turn (s1 s2 … s1 s2 …), so a budget stop leaves an even spread. Returns
    the records and the session's results folder."""
    session = ctx.results / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out: list[Record] = []
    for attempt in range(1, repeat + 1):
        for s in scenarios:
            if not ctx.budget.can_start():
                ctx.say(f"hc-live: stopping: {ctx.budget.stopped}")
                return out, session
            ctx.say(f"hc-live: {s.id} #{attempt}: {shlex.quote(s.task)}")
            rec = run_one(ctx, s, attempt, session / s.id / f"{attempt:02d}")
            verdict = "pass" if rec.passed else f"FAIL ({rec.cause}: {rec.why})"
            ctx.say(
                f"hc-live:   {verdict} · {rec.duration_s:.1f}s · ${rec.cost_usd:.3f} · "
                f"spent ${ctx.budget.spent_usd:.2f}/${ctx.budget.limit_usd:.2f}"
            )
            out.append(rec)
            if ctx.budget.stopped:
                ctx.say(f"hc-live: stopping: {ctx.budget.stopped}")
                return out, session
    return out, session
