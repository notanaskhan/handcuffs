"""Live harness: the report, the harness-side VM guard, the hc launchers and the CLI (offline, fakes only)."""

import ast
import os
import shlex
from pathlib import Path
from typing import Any

import pytest

from hc.cli import harness_vm
from unit.live.support import LIVE, ROOT, FakeEnv, Result, fail, ok

from hclive import cli, launch, report, vmguard  # isort: skip
from hclive.env import SshEnv  # isort: skip


def rec(sid: str, level: int, passed: bool, cost: float = 0.1, **kw: Any) -> dict[str, Any]:
    return {"scenario": sid, "level": level, "attempt": 1, "passed": passed, "cost_usd": cost, **kw}


def test_summary_rates_sign_off_failures_and_spend(tmp_path: Path) -> None:
    records = [rec("a", 1, True) for _ in range(10)] + [rec("b", 1, i != 0) for i in range(10)]
    records += [
        rec("c", 2, False, cause="gate", why="step 2 tap denied"),
        rec("c", 2, True, cost_estimated=True),
    ]
    s = report.summarize(records, limit_usd=25.0)
    assert s["levels"]["1"] == {
        "passed": 19,
        "runs": 20,
        "rate": 0.95,
        "scenarios": ["a", "b"],
        "signed_off": True,
    }
    assert s["levels"]["2"]["signed_off"] is False  # 2 runs is not a sign-off
    assert s["scenarios"]["c"] == {"level": 2, "passed": 1, "runs": 2, "rate": 0.5}
    assert s["causes"] == {"unknown": 1, "gate": 1} and s["spend"]["estimated"] is True
    assert s["spend"]["total_usd"] == 2.2 and s["spend"]["runs"] == 22
    md = report.markdown(s)
    assert "| 1 | 19/20 | 95% | yes |" in md and "**gate**: step 2 tap denied" in md and "of $25.00" in md
    assert (report.write(tmp_path, s)).read_text() == md and (tmp_path / "report.json").exists()


def test_eight_of_ten_is_not_signed_off() -> None:
    s = report.summarize([rec("a", 1, i < 8) for i in range(10)])
    assert s["levels"]["1"]["signed_off"] is False


def vm(
    hv: str = "1",
    stat: str = "0 644 Regular File",
    body: bytes = b"handcuffs live harness vm\n",
    parent: str = "0 755 Directory",
) -> FakeEnv:
    def handler(argv: list[str], stdin: str) -> Result | str | None:
        if argv[0] == "/usr/sbin/sysctl":
            return hv
        if argv[0] == "/usr/bin/stat":
            if argv[-1] == "/var/db":
                return parent
            return stat if stat else fail("No such file")
        if argv[0] == "/bin/cat":
            return Result(0, body)
        return None

    return FakeEnv(handler)


def test_vmguard_accepts_only_a_marked_vm() -> None:
    assert vmguard.check(vm()).ok
    assert not vmguard.check(vm(hv="0")).ok
    assert not vmguard.check(vm(hv="")).ok
    assert not vmguard.check(vm(stat="")).ok
    assert not vmguard.check(vm(stat="501 644 Regular File")).ok
    assert not vmguard.check(vm(stat="0 666 Regular File")).ok
    assert not vmguard.check(vm(stat="0 644 Symbolic Link")).ok
    assert not vmguard.check(vm(body=b"nope\n")).ok
    assert not vmguard.check(vm(parent="501 755 Directory")).ok
    assert not vmguard.check(vm(parent="0 777 Directory")).ok


def test_harness_and_hc_agree_on_the_marker() -> None:
    assert vmguard.MARKER == harness_vm.MARKER
    assert (vmguard.MARKER_TEXT + "\n").encode() == harness_vm.MARKER_TEXT


def test_hc_argv_is_always_live_with_harness_confirm() -> None:
    argv = launch.hc_argv(["hc"], 'Open "Calc"; rm -rf /', "com.apple.finder")
    assert argv == [
        "hc",
        "run",
        'Open "Calc"; rm -rf /',
        "--app",
        "com.apple.finder",
        "--live",
        "--harness-confirm",
    ]


def test_terminal_script_quotes_everything() -> None:
    line = launch.terminal_script(["hc", "run", "it's $(x)", "--app", "a"], "/repo dir", "/tmp/hclive/r 1")
    assert shlex.quote("it's $(x)") in line and "'/repo dir'" in line and "</dev/null" in line
    assert line.count("HC_HARNESS_VM=1") == 1 and "wait $!" in line


def test_terminal_run_stop_escalates(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    def handler(argv: list[str], stdin: str) -> Result | str | None:
        if argv[0] == "/bin/kill":
            sent.append(argv[1])
            return ""
        if argv[1].endswith("/pid"):
            return "4242\n"
        return None  # no exit file yet

    run = launch.TerminalRun(FakeEnv(handler), "/tmp/hclive/x")
    monkeypatch.setattr(run, "wait", lambda timeout: None)
    run.stop()
    assert sent == ["-INT", "-TERM", "-KILL"]


def test_direct_launcher_sets_the_vm_flag_only_for_hc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_popen(argv: Any, **kw: Any) -> Any:
        seen.update(kw, argv=argv)
        return object()

    monkeypatch.setattr(launch, "popen", fake_popen)
    monkeypatch.delenv("HC_HARNESS_VM", raising=False)
    launch.DirectLauncher(cwd="/repo").start(["hc", "run"], str(tmp_path / "r"))
    assert seen["env"]["HC_HARNESS_VM"] == "1" and "HC_HARNESS_VM" not in os.environ


def test_ssh_env_quotes_one_command_line() -> None:
    argv = SshEnv("vm@harness").argv(["/bin/cat", "/a b"])
    assert argv[:2] == ["/usr/bin/ssh", "-o"] and argv[-2:] == ["--", "/bin/cat '/a b'"]
    with pytest.raises(ValueError):
        SshEnv("-oProxyCommand=x")


def test_cli_refuses_outside_the_vm(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    env = vm(hv="0")
    monkeypatch.setattr(cli, "_env", lambda ssh: env)
    assert cli.main(["run", "--scenario", "l1-new-tab"]) == 3
    assert "refused: not a VM" in capsys.readouterr().out
    assert [c[0][0] for c in env.calls] == ["/usr/sbin/sysctl"]  # nothing else touched
    assert cli.main(["check", "--scenario", "l1-new-tab"]) == 3


def test_cli_validate_list_dry_run(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_env", lambda ssh: pytest.fail("dry run touched a machine"))
    assert cli.main(["validate"]) == 0
    assert cli.main(["list", "--level", "2"]) == 0
    assert cli.main(["run", "--level", "1", "--repeat", "3", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "scenarios OK" in out and "l2-youtube-pause" in out and "x 3 =" in out
    assert cli.main(["run", "--scenario", "nope", "--dry-run"]) == 2


def test_report_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "a" / "01").mkdir(parents=True)
    (tmp_path / "a" / "01" / "record.json").write_text(
        '{"scenario": "a", "level": 1, "attempt": 1, "passed": true}'
    )
    assert cli.main(["report", str(tmp_path)]) == 0
    assert "| a | 1 | 1/1 |" in capsys.readouterr().out and ok().ok


# --- guardrails -----------------------------------------------------------------------------------


def _sources(root: Path) -> list[tuple[Path, str]]:
    return [(p, p.read_text(encoding="utf-8")) for p in sorted(root.rglob("*.py"))]


def test_brain_never_imports_the_harness() -> None:
    for path, text in _sources(ROOT / "brain/hc"):
        for node in ast.walk(ast.parse(text)):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else ([node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            )
            assert not any(n.split(".")[0] == "hclive" for n in names), path


def test_only_the_launchers_set_the_vm_flag_and_only_for_hc() -> None:
    hits = [p.name for p, text in _sources(LIVE / "hclive") if "HC_HARNESS_VM" in text]
    assert hits == ["launch.py"]
    brain = [p.relative_to(ROOT).as_posix() for p, t in _sources(ROOT / "brain/hc") if "HC_HARNESS_VM" in t]
    assert brain == ["brain/hc/cli/harness_vm.py"]
    flag = [
        p.relative_to(ROOT).as_posix() for p, t in _sources(ROOT / "brain/hc") if "--harness-confirm" in t
    ]
    assert sorted(flag) == [
        "brain/hc/cli/harness_vm.py",
        "brain/hc/cli/run_cmd.py",
        "brain/hc/core/proc_path.py",
        "brain/hc/session/run_text.py",
    ]


def test_the_client_never_inherits_the_vm_flag() -> None:
    from hc.cli import spawn

    env = spawn.client_env(7, Path("/run/brain.sock"), {"HOME": "/Users/x", "HC_HARNESS_VM": "1"})
    assert "HC_HARNESS_VM" not in env


def test_attestation_is_used_only_at_the_phrase() -> None:
    """Security review LOW: attested() is called only by run_cmd._ask_phrase; no brain module builds a Probe
    or sets the test seams; the flag is read only by run_task."""
    callers, builders, reads = [], [], []
    for path, text in _sources(ROOT / "brain/hc"):
        rel = path.relative_to(ROOT).as_posix()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Attribute) and node.attr == "attested":
                callers.append(rel)
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "attr", getattr(node.func, "id", "")) == "Probe"
            ):
                builders.append(f"{rel}:{len(node.args) + len(node.keywords)}")
            if isinstance(node, ast.keyword) and node.arg in ("harness_probe", "owner_uid"):
                builders.append(f"{rel}:seam")
            if isinstance(node, ast.Attribute) and node.attr == "harness_confirm":
                reads.append(rel)
    assert callers == ["brain/hc/cli/run_cmd.py"]
    assert builders == ["brain/hc/cli/harness_vm.py:0"]  # attested()'s default Probe()
    assert reads == ["brain/hc/cli/run_cmd.py"]
    assert harness_vm.Probe().owner_uid == 0 and harness_vm.ENV_NAME == "HC_HARNESS_VM"
