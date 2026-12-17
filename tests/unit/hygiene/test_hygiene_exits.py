"""F174 test step 2: a clean repo exits 0, and every other exit path (contract §1.9, §1.5, §1.7, §1.8)."""

import os
import stat
from pathlib import Path

import pytest

from hc.cli.hygiene import report
from unit.hygiene.hygiene_kit import AT, NOREPLY, USERS, Kit, Repo, rand


@pytest.fixture
def kit(tmp_path: Path) -> Kit:
    return Kit(tmp_path)


def _clean(kit: Kit, name: str = "repo") -> Repo:
    r = kit.repo(name)
    r.commit(
        "clean",
        {
            "README.md": (
                f"Mail {NOREPLY} or user{AT}example.com; remote git{AT}github.com:o/r.git; icon{AT}2x.png\n"
                f"Paths: {USERS}Shared/x {USERS}$USER/x ~/x\n"
                "Commit 0123456789abcdef0123456789abcdef01234567, uuid 123e4567-e89b-12d3-a456-426614174000\n"
                "Prose about sk-abc and risk-free keys.\n"
            ),
            "src/code.py": "token = self._token\napi_key=<your key>\n",
        },
    )
    return r


def test_clean_repo_exits_0(kit: Kit) -> None:
    r = _clean(kit)
    run = kit.run("--repo", str(r.path))
    assert run.code == 0
    assert run.out.splitlines()[-1].startswith("0 findings")


def test_findings_exit_1(kit: Kit) -> None:
    r = _clean(kit)
    r.commit("leak", {"x.txt": kit.canary(f"a.b{rand(4)}{AT}corp-mail.io") + "\n"})
    assert kit.run("--repo", str(r.path)).code == 1


def test_not_a_repo(kit: Kit) -> None:
    (kit.tmp / "plain").mkdir()
    run = kit.run("--repo", str(kit.tmp / "plain"))
    assert run.code == 2
    assert "not a git repository" in run.out


def test_git_missing(kit: Kit) -> None:
    r = _clean(kit)
    (kit.tmp / "empty-bin").mkdir()
    run = kit.run("--repo", str(r.path), env={"PATH": str(kit.tmp / "empty-bin")})
    assert run.code == 2
    assert "git not found" in run.out


def test_shallow_clone_refused(kit: Kit) -> None:
    r = _clean(kit)
    r.commit("two", {"b.txt": "b\n"})
    r.git("clone", "-q", "--depth", "1", f"file://{r.path}", str(kit.tmp / "shallow"))
    run = kit.run("--repo", str(kit.tmp / "shallow"))
    assert run.code == 2
    assert "shallow or partial clone" in run.out


def test_partial_clone_refused(kit: Kit) -> None:
    r = _clean(kit)
    r.git("config", "core.repositoryformatversion", "1")
    r.git("config", "extensions.partialclone", "origin")
    run = kit.run("--repo", str(r.path))
    assert run.code == 2
    assert "shallow or partial clone" in run.out


def test_unknown_argument_not_echoed(kit: Kit) -> None:
    secret = kit.canary("--sk-ant-" + rand(30))
    run = kit.run(secret)
    assert run.code == 2
    assert "bad arguments" in run.out


def test_short_deny_name(kit: Kit) -> None:
    r = _clean(kit)
    deny = kit.tmp / "deny.txt"
    deny.write_text("Zorblax Quentworth\nAb\n")
    kit.canary("Zorblax Quentworth")
    run = kit.run("--repo", str(r.path), "--deny-list", str(deny))
    assert run.code == 2
    assert "line 2" in run.out


def test_missing_given_deny_list(kit: Kit) -> None:
    r = _clean(kit)
    run = kit.run("--repo", str(r.path), "--deny-list", str(kit.tmp / "nope.txt"))
    assert run.code == 2


def test_deny_list_inside_repo_refused(kit: Kit) -> None:
    r = _clean(kit)
    r.commit("deny", {"names.txt": "Zorblax Quentworth\n"})
    kit.canary("Zorblax Quentworth")
    assert kit.run("--repo", str(r.path), "--deny-list", str(r.path / "names.txt")).code == 2
    os.symlink(r.path / "names.txt", kit.tmp / "outside-link.txt")
    assert kit.run("--repo", str(r.path), "--deny-list", str(kit.tmp / "outside-link.txt")).code == 2
    r.write("untracked-names.txt", "Zorblax Quentworth\n")
    assert kit.run("--repo", str(r.path), "--deny-list", str(r.path / "untracked-names.txt")).code == 2


def test_deny_list_ignored_inside_repo_is_fine(kit: Kit) -> None:
    r = _clean(kit)
    r.commit("ignore", {".gitignore": "local-names.txt\n"})
    r.write("local-names.txt", "Zorblax Quentworth\n")
    kit.canary("Zorblax Quentworth")
    assert kit.run("--repo", str(r.path), "--deny-list", str(r.path / "local-names.txt")).code == 0


def test_allow_list(kit: Kit) -> None:
    r = _clean(kit)
    key = kit.canary("sk-ant-api03-" + rand(30))
    r.commit("fixture", {"tests/fake.py": f"KEY = '{key}'\n"})
    assert kit.run("--repo", str(r.path)).code == 1
    fp = report.fp("secret.key", key)
    r.commit("allow", {".hygiene-allow": f"secret.key tests/fake.py fp:{fp} # fake key for a test\n"})
    run = kit.run("--repo", str(r.path))
    assert run.code == 0
    assert "(2 allowed by .hygiene-allow, not shown)" in run.out  # the commit and the working tree
    shown = kit.run("--repo", str(r.path), "--show-allowed")
    assert shown.code == 0
    assert sum(line.startswith("allowed  secret.key") for line in shown.out.splitlines()) == 2


def test_bad_allow_list_exits_2(kit: Kit) -> None:
    r = _clean(kit)
    r.commit("allow", {".hygiene-allow": "secret.key *.py # too broad\n"})
    run = kit.run("--repo", str(r.path))
    assert run.code == 2
    assert ".hygiene-allow line 1" in run.out


def _script(path: Path, marker: Path) -> str:
    path.write_text(f'#!/bin/sh\ntouch "{marker}"\ncat\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_hostile_config_runs_nothing(kit: Kit) -> None:
    r = _clean(kit)
    marks = kit.tmp / "marks"
    marks.mkdir()
    bins = kit.tmp / "bins"
    bins.mkdir()
    flags = ("fsmonitor", "gpg", "external", "textconv", "smudge", "clean", "process", "pager")
    s = {n: _script(bins / n, marks / n) for n in flags}
    r.commit("attrs", {".gitattributes": "* diff=evil filter=evil\n", "a.txt": "a\n"})
    for key, value in (
        ("core.fsmonitor", s["fsmonitor"]),
        ("gpg.program", s["gpg"]),
        ("log.showSignature", "true"),
        ("diff.external", s["external"]),
        ("diff.evil.textconv", s["textconv"]),
        ("filter.evil.smudge", s["smudge"]),
        ("filter.evil.clean", s["clean"]),
        ("filter.evil.process", s["process"]),
        ("core.pager", s["pager"]),
    ):
        r.git("config", key, value)
    head, tree = r.git("rev-parse", "HEAD"), r.git("rev-parse", "HEAD^{tree}")
    signed = (
        f"tree {tree}\nparent {head}\nauthor T <{NOREPLY}> 1700000000 +0000\n"
        f"committer T <{NOREPLY}> 1700000000 +0000\n"
        "gpgsig -----BEGIN PGP SIGNATURE-----\n abc\n -----END PGP SIGNATURE-----\n\nsigned\n"
    )
    oid = r.git("hash-object", "-t", "commit", "-w", "--stdin", "--literally", stdin=signed.encode())
    r.git("update-ref", "refs/heads/signed", oid)
    r.write("a.txt", "changed\n")  # a dirty tracked file, so a status-like refresh would run filters
    run = kit.run("--repo", str(r.path))
    assert run.code == 0
    assert sorted(p.name for p in marks.iterdir()) == []


def test_inherited_git_env_is_ignored(kit: Kit) -> None:
    clean = _clean(kit, "clean")
    other = kit.repo("other")
    other.commit("leak", {"x.txt": kit.canary(f"o.ther{rand(4)}{AT}corp-mail.io") + "\n"})
    run = kit.run(
        "--repo",
        str(clean.path),
        env={"GIT_DIR": str(other.path / ".git"), "GIT_WORK_TREE": str(other.path), "GIT_INDEX_FILE": "x"},
    )
    assert run.code == 0
