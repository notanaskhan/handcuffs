"""F174 test step 3: the tool's own output never holds a matched value (contract §1.4, forced cases)."""

import contextlib
import io
from pathlib import Path

import pytest

from hc.devtools.hygiene import cli, history, report
from unit.devtools.hygiene_kit import AT, Kit, Repo, rand


@pytest.fixture
def kit(tmp_path: Path) -> Kit:
    return Kit(tmp_path)


def _leaky(kit: Kit) -> Repo:
    r = kit.repo()
    r.commit("leak", {"a.txt": kit.canary(f"l.eak{rand(4)}{AT}corp-mail.io") + "\n"})
    return r


def test_exception_prints_only_its_type(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    r = _leaky(kit)
    secret = kit.canary("sk-ant-api03-" + rand(30))

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError(f"bad value {secret}")

    monkeypatch.setattr(history, "scan_history", boom)
    run = kit.run("--repo", str(r.path))
    assert run.code == 2
    assert run.out.strip() == "hygiene: internal error (RuntimeError)"


def test_ctrl_c_is_quiet(kit: Kit, monkeypatch: pytest.MonkeyPatch) -> None:
    r = _leaky(kit)

    def interrupt(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(history, "scan_history", interrupt)
    run = kit.run("--repo", str(r.path))
    assert (run.code, run.out) == (130, "")


class _ClosedPipe(io.StringIO):
    def write(self, s: str) -> int:
        raise BrokenPipeError


def test_broken_pipe_is_quiet(kit: Kit) -> None:
    r = _leaky(kit)
    err = io.StringIO()
    with contextlib.redirect_stdout(_ClosedPipe()), contextlib.redirect_stderr(err):
        code = cli.main(["--repo", str(r.path)])
    assert code == 141
    assert err.getvalue() == ""


def test_non_utf8_blob(kit: Kit) -> None:
    r = kit.repo()
    mail = kit.canary(f"b.ytes{rand(4)}{AT}corp-mail.io")
    r.commit("bytes", {"latin.txt": b"\xff\xfe caf\xe9 " + mail.encode() + b"\n"})
    run = kit.run("--repo", str(r.path))
    assert [(f.rule, f.where, f.line) for f in run.at("latin.txt")] == [
        ("pii.email", r.git("rev-parse", "HEAD")[:12], 1),
        ("pii.email", "worktree", 1),
    ]


def test_hostile_paths_are_escaped(kit: Kit) -> None:
    r = kit.repo()
    r.commit("base", {"base.txt": "x\n"})
    for name in (b"bad\xffname.txt", b"new\nline.txt", "rtl\u202etxt.md".encode()):
        oid = r.blob((kit.canary(f"p.ath{rand(4)}{AT}corp-mail.io") + "\n").encode())
        r.index_add("100644", oid, name)
    r.git("commit", "-q", "-m", "odd names")
    run = kit.run("--repo", str(r.path))
    paths = {f.path for f in run.findings()}
    assert {"bad\\xffname.txt", "new\\u000aline.txt", "rtl\\u202etxt.md"} <= paths
    assert "\u202e" not in run.out


def test_escape() -> None:
    assert report.escape("a\\b") == "a\\\\b"
    assert report.escape("zero\u200bwidth") == "zero\\u200bwidth"
    assert report.escape("sep\u2028x") == "sep\\u2028x"
    assert report.escape(b"\xff".decode("utf-8", "surrogateescape")) == "\\xff"
    assert report.escape("caf\u00e9") == "caf\u00e9"


def test_fp_is_stable_and_short() -> None:
    assert report.fp("pii.email", "a") == report.fp("pii.email", "a")
    assert report.fp("pii.email", "a") != report.fp("pii.name", "a")
    assert len(report.fp("x", "y")) == 12
