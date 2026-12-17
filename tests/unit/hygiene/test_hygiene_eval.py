"""F174 evaluator MEDIUMs: whole-blob history scans (no line dedupe), `git replace` can't hide a blob,
and git's own stderr never reaches the terminal (checked at the file-descriptor level)."""

from pathlib import Path

import pytest

from hc.cli.hygiene import cli
from unit.hygiene.hygiene_kit import USERS, Kit, rand


@pytest.fixture
def kit(tmp_path: Path) -> Kit:
    return Kit(tmp_path)


def test_new_name_line_before_an_old_value_line(kit: Kit) -> None:
    r = kit.repo()
    value = kit.canary("Zq9" + rand(12) + "7")
    r.commit("c1", {"conf/app.yml": f"description:\n  {value}\n"})
    c2 = r.commit("c2", {"conf/app.yml": f"password:\n  {value}\n"})
    r.commit("c3", remove=("conf/app.yml",))
    run = kit.run("--repo", str(r.path))
    assert [(f.rule, f.where) for f in run.at("conf/app.yml")] == [("secret.assign", c2[:12])]


def test_name_split_across_a_new_and_an_old_line(kit: Kit) -> None:
    r = kit.repo()
    deny = kit.tmp / "deny.txt"
    deny.write_text(kit.canary("Bob Quixwell") + "\n")
    r.commit("c1", {"thanks.md": "Thanks to Florian\nQuixwell for the review.\n"})
    c2 = r.commit("c2", {"thanks.md": "Thanks to Bob\nQuixwell for the review.\n"})
    r.commit("c3", remove=("thanks.md",))
    run = kit.run("--repo", str(r.path), "--deny-list", str(deny))
    assert [(f.rule, f.where) for f in run.at("thanks.md")] == [("pii.name", c2[:12])]


def test_git_replace_cannot_hide_a_blob(kit: Kit) -> None:
    r = kit.repo()
    leak = kit.canary(f"{USERS}somebody{rand(4)}")
    c1 = r.commit("leak", {"notes.txt": f"{leak}/x\n"})
    secret_blob = r.git("rev-parse", "HEAD:notes.txt")
    clean_blob = r.blob(b"nothing here\n")
    r.git("replace", secret_blob, clean_blob)
    run = kit.run("--repo", str(r.path))
    assert [(f.rule, f.where) for f in run.at("notes.txt") if f.where != "worktree"] == [
        ("path.local", c1[:12])
    ]


def test_git_stderr_never_reaches_the_terminal(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "nope" / "Users" / "somebody"
    code = cli.main(["--repo", str(bad)])
    out, err = capfd.readouterr()
    assert code == 2
    text = out + err
    assert "/Users/" not in text and str(tmp_path) not in text and "nope" not in text
    assert "fatal" not in text
