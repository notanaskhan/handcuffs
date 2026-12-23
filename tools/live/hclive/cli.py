"""`hc-live` (tools/hc-live): the live scenario harness. docs/live/README.md says how to run it.

hc-live list [--level N] [--tag T]                  scenarios, no machine touched
hc-live validate                                    load every scenario file strictly
hc-live run --level 1 [--repeat 3] [--budget 25]    run in the harness VM (refuses anywhere else)
    [--scenario ID] [--tag T] [--ssh USER@VM --vm-repo PATH] [--hc CMD] [--results DIR]
    [--reset-hook CMD] [--reserve USD] [--shot-every S] [--dry-run]
    [--have NEED ...]   only scenarios whose `needs` the VM has (the rest are skipped, not failed)
    [--wording task|paraphrases|holdout|all]   which wordings to run (default task)
hc-live check --scenario ID [--ssh USER@VM]         only the end-state checks, read-only (VM only)
hc-live report DIR                                  rebuild report.md from a results folder
"""

import argparse
import dataclasses
import shlex
import sys
from collections.abc import Sequence
from pathlib import Path

from hclive import checks, report, setup_steps, vmguard
from hclive.budget import Budget
from hclive.env import Env, LocalEnv, SshEnv
from hclive.launch import DirectLauncher, Launcher, TerminalLauncher
from hclive.record import load_all
from hclive.runner import Context, run_all
from hclive.scenario import WORDINGS, Scenario, ScenarioError, load_dir, select

REPO = Path(__file__).resolve().parents[3]
SCENARIOS = REPO / "tests/live/scenarios"
RESULTS = REPO / "live-results"
DEFAULT_BUDGET = 25.0


def load(folder: Path = SCENARIOS) -> list[Scenario]:
    return load_dir(folder, setup_kinds=setup_steps.KINDS, check_kinds=checks.KINDS)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hc-live", description="handcuffs live scenario harness")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("list", "run", "check"):
        s = sub.add_parser(name)
        s.add_argument("--level", type=int, action="append", default=[])
        s.add_argument("--scenario", action="append", default=[])
        s.add_argument("--tag", action="append", default=[])
        s.add_argument("--scenarios", type=Path, default=SCENARIOS)
        s.add_argument(
            "--have", action="append", default=None, help="a need the VM has (repeat); skips the rest"
        )
        if name != "list":
            s.add_argument("--ssh", default=None, help="drive the VM over ssh ([user@]host)")
    sub.add_parser("validate").add_argument("--scenarios", type=Path, default=SCENARIOS)
    run = sub.choices["run"]
    run.add_argument("--repeat", type=int, default=1)
    run.add_argument("--budget", type=float, default=DEFAULT_BUDGET, help="hard stop in USD (default 25)")
    run.add_argument("--reserve", type=float, default=1.0, help="USD held back for the next run")
    run.add_argument("--hc", default="uv run --locked hc", help="how to start hc in the VM")
    run.add_argument("--vm-repo", default=None, help="the repo checkout inside the VM (with --ssh)")
    run.add_argument("--vm-tmp", default="/tmp/hclive", help="hc output folder inside the VM (with --ssh)")
    run.add_argument("--results", type=Path, default=RESULTS)
    run.add_argument("--reset-hook", default="", help="host command run before every run (snapshot restore)")
    run.add_argument("--shot-every", type=float, default=2.0)
    run.add_argument("--dry-run", action="store_true", help="print the plan; touch nothing")
    run.add_argument("--wording", choices=WORDINGS, default="task", help="task, paraphrases, holdout or all")
    sub.add_parser("report").add_argument("folder", type=Path)
    return p


def _env(ssh: str | None) -> Env:
    return SshEnv(ssh) if ssh else LocalEnv()


def _guard(env: Env, out: Out) -> bool:
    verdict = vmguard.check(env)
    if not verdict.ok:
        out(
            f"hc-live: refused: {verdict.why}. Live scenarios run only in the harness VM "
            "(docs/live/README.md)."
        )
    return verdict.ok


class Out:
    def __call__(self, line: str) -> None:
        print(line, flush=True)


def _picked(a: argparse.Namespace) -> list[Scenario]:
    return select(load(a.scenarios), levels=a.level, ids=a.scenario, tags=a.tag, have=a.have)


def wordings(scenarios: Sequence[Scenario], which: str) -> list[Scenario]:
    """One run per wording: the task keeps the scenario id, other wordings get `<id>~p1`, `<id>~h1`, ..."""
    out: list[Scenario] = []
    for s in scenarios:
        for label, text in s.wordings(which):
            out.append(s if label == "task" else dataclasses.replace(s, id=f"{s.id}~{label}", task=text))
    return out


def cmd_run(a: argparse.Namespace, out: Out) -> int:
    picked = wordings(_picked(a), a.wording)
    if not picked or a.repeat < 1:
        out("hc-live: nothing to run")
        return 2
    budget = Budget(limit_usd=a.budget, reserve_usd=a.reserve)
    out(
        f"hc-live: {len(picked)} scenarios x {a.repeat} = {len(picked) * a.repeat} runs, "
        f"budget ${a.budget:.2f}"
    )
    if a.dry_run:
        for s in picked:
            task = s.render(s.task)
            out(f"  L{s.level} {s.id}: {task!r} (--app {s.app}, {s.timeout_s}s, needs {list(s.needs)})")
        return 0
    env = _env(a.ssh)
    if not _guard(env, out):
        return 3
    launcher: Launcher
    if a.ssh:
        if not a.vm_repo:
            out("hc-live: --ssh needs --vm-repo (the repo checkout inside the VM)")
            return 2
        launcher = TerminalLauncher(env, a.vm_repo)
    else:
        launcher = DirectLauncher(cwd=str(REPO))
    ctx = Context(
        env=env,
        launcher=launcher,
        budget=budget,
        results=a.results,
        hc=shlex.split(a.hc),
        run_root=a.vm_tmp if a.ssh else None,
        reset_hook=shlex.split(a.reset_hook),
        shot_every_s=a.shot_every,
        say=out,
    )
    records, session = run_all(ctx, picked, a.repeat)
    if not records:
        out(f"hc-live: no runs ({budget.stopped or 'nothing started'})")
        return 4
    summary = report.summarize(load_all(session), limit_usd=a.budget, stopped=budget.stopped)
    path = report.write(session, summary)
    out(report.markdown(summary))
    out(f"hc-live: report {path}")
    return 0 if all(r.passed for r in records) and not budget.stopped else 1


def cmd_check(a: argparse.Namespace, out: Out) -> int:
    env = _env(a.ssh)
    if not _guard(env, out):
        return 3
    failed = 0
    for s in _picked(a):
        for c in s.checks:
            got = checks.run_check(env, c.kind, c.params, {})
            failed += not got.passed
            out(f"{s.id}: {c.kind}: {got.status}: {got.evidence}")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    a = _parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    out = Out()
    try:
        if a.cmd == "validate":
            found = load(a.scenarios)
            out(f"hc-live: {len(found)} scenarios OK")
            return 0
        if a.cmd == "list":
            for s in _picked(a):
                out(f"L{s.level} {s.id:32} {s.render(s.task)}  [{', '.join(s.tags)}]")
            return 0
        if a.cmd == "report":
            summary = report.summarize(load_all(a.folder))
            out(report.markdown(summary))
            report.write(a.folder, summary)
            return 0
        if a.cmd == "check":
            return cmd_check(a, out)
        return cmd_run(a, out)
    except ScenarioError as exc:
        out(f"hc-live: scenario error: {exc}")
        return 2
