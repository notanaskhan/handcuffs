"""F174 security-review LOWs fixed before launch: a value on the line after its name, grafts,
and a symlinked parent directory in the working tree."""

import os
import shutil
from pathlib import Path

import pytest

from unit.hygiene.hygiene_kit import AT, Kit, rand


@pytest.fixture
def kit(tmp_path: Path) -> Kit:
    return Kit(tmp_path)


def test_value_on_the_line_after_its_name_is_found_despite_line_dedupe(kit: Kit) -> None:
    r = kit.repo()
    r.commit("v1", {"conf/app.yml": "password:\n  <set-me>\n"})
    value = kit.canary("Qz" + rand(12) + "9")
    v2 = r.commit("v2", {"conf/app.yml": f"password:\n  {value}\n"})
    r.commit("rm", remove=("conf/app.yml",))
    run = kit.run("--repo", str(r.path))
    assert [(f.rule, f.where) for f in run.at("conf/app.yml")] == [("secret.assign", v2[:12])]


def test_grafts_refused(kit: Kit) -> None:
    r = kit.repo()
    r.commit("one", {"a.txt": "a\n"})
    two = r.commit("two", {"b.txt": "b\n"})
    (r.path / ".git" / "info").mkdir(exist_ok=True)
    (r.path / ".git" / "info" / "grafts").write_text(f"{two}\n")
    run = kit.run("--repo", str(r.path))
    assert run.code == 2
    assert "grafts" in run.out


def test_symlinked_parent_directory_is_not_followed(kit: Kit) -> None:
    r = kit.repo()
    r.commit("sub", {"sub/notes.txt": "nothing here\n"})
    outside = kit.tmp / "outside"
    outside.mkdir()
    mail = kit.canary(f"o.ut{rand(4)}{AT}corp-mail.io")
    (outside / "notes.txt").write_text(f"{mail}\n")
    shutil.rmtree(r.path / "sub")
    os.symlink("../outside", r.path / "sub")  # relative: its target string holds no local path
    run = kit.run("--repo", str(r.path))
    assert run.code == 0
    assert "(1 not regular)" in run.out
