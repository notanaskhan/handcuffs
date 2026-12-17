"""F174 test step 1: planted canaries are each found with the commit that introduced them (contract §3)."""

import os
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from hc.devtools.hygiene import report
from unit.devtools.hygiene_kit import AT, PRIV, USERS, Found, Kit, Repo, Run, rand

MAIL = "corp-mail.io"


@dataclass
class World:
    kit: Kit
    repo: Repo
    deny: Path
    sha: dict[str, str] = field(default_factory=dict)
    v: dict[str, str] = field(default_factory=dict)


def _mail(kit: Kit, who: str) -> str:
    return kit.canary(f"{who}.{rand(6)}{AT}{MAIL}")


def _build(kit: Kit) -> World:
    r = kit.repo()
    w = World(kit, r, kit.tmp / "deny.txt")
    v, sha = w.v, w.sha
    sha["ignore"] = r.commit("ignore", {".gitignore": "ignored.txt\n"})
    v["sk"] = kit.canary("sk-ant-api03-" + rand(32))
    sha["c1"] = r.commit("add a", {"src/a.py": f"import os\n\nKEY = '{v['sk']}'\n"})
    sha["c2"] = r.commit("rm a", remove=("src/a.py",))
    v["akia"] = kit.canary("AKIA" + rand(16).upper())
    sha["c3"] = r.commit("aws", {"config/x.toml": f'[aws]\nid = "{v["akia"]}"\n'})
    v["xapi"] = kit.canary("sk_test_" + rand(24))
    sha["c4"] = r.commit("env", {"env.sample": f"X_API_KEY={v['xapi']}\n"})
    v["cred"] = kit.canary("admin:" + "hunter2")
    db = f"primary https://{v['cred']}{AT}db.internal\nmirror ssh://git{AT}host\nalt https://user:${{PW}}{AT}h\n"
    sha["c5"] = r.commit("db", {"deploy/db.txt": db})
    v["pw"] = kit.canary("Q" + rand(14) + "7")
    v["ppw"] = kit.canary("p" + AT + "ss,w0rd!" + rand(6) + "{q}")
    sha["c6"] = r.commit(
        "ini",
        {
            "conf/a.ini": f'password = "{v["pw"]}"\ntoken = self._token\n',
            "conf/b.ini": f'password="{v["ppw"]}"\n',
        },
    )
    v["env"] = kit.canary(rand(40))
    sha["c7"] = r.commit("fixture", {"data/fixture.txt": f"value {v['env']}\n"})
    v["jane"] = kit.canary(f"jane.doe{AT}acme-corp.dev")
    v["janenr"] = kit.canary(f"jane.noreply{AT}acme-corp.dev")
    sha["c8"] = r.commit("team", {"docs/team.md": f"Lead: {v['jane']}\nBackup: {v['janenr']}\n"})
    v["author"] = _mail(kit, "r.real")
    sha["c9"] = r.commit("plain", {"plain.txt": "x\n"}, author_email=v["author"])
    v["msg"] = _mail(kit, "m.writer")
    sha["c10"] = r.commit(f"thanks {v['msg']}")
    v["mergetag"] = _mail(kit, "t.agger")
    head, tree = r.git("rev-parse", "HEAD"), r.git("rev-parse", "HEAD^{tree}")
    raw = (
        f"tree {tree}\nparent {head}\nauthor T <{'1+t' + AT + 'users.noreply.github.com'}> 1700000000 +0000\n"
        f"committer T <{'1+t' + AT + 'users.noreply.github.com'}> 1700000000 +0000\n"
        f"mergetag object {head}\n type commit\n tag v0\n"
        f" tagger T <{v['mergetag']}> 1700000000 +0000\n \n m\n"
        "\nmerge with tag\n"
    )
    sha["mt"] = r.git("hash-object", "-t", "commit", "-w", "--stdin", "--literally", stdin=raw.encode())
    r.git("update-ref", "refs/heads/mt", sha["mt"])
    v["users"] = kit.canary(f"{USERS}someone")
    v["tmp"] = kit.canary(f"{PRIV}tmp/{rand(8)}")
    sha["c11"] = r.commit("notes", {"notes.md": f"see {v['users']}/projects\nlog at {v['tmp']}\n"})
    v["name"] = kit.canary("Zorblax Quentworth")
    sha["c12"] = r.commit("people", {"people.txt": f"Met {v['name']} today.\n"})
    r.git("checkout", "-q", "-b", "side")
    v["side"] = kit.canary("sk-proj-" + rand(30))
    sha["side"] = r.commit("side", {"side.txt": f"{v['side']}\n"})
    r.git("checkout", "-q", "main")
    r.git("checkout", "-q", "-b", "feat")
    r.commit("feat", {"feat.txt": "feat\n"})
    r.git("checkout", "-q", "main")
    r.commit("main", {"main.txt": "main\n"})
    r.git("merge", "-q", "--no-ff", "--no-commit", "feat")
    v["evil"] = _mail(kit, "e.vil")
    r.write("evil.txt", f"{v['evil']}\n")
    r.git("add", "evil.txt")
    r.git("commit", "-q", "-m", "merge feat")
    sha["merge"] = r.git("rev-parse", "HEAD")
    v["tagmsg"] = _mail(kit, "t.msg")
    r.git("tag", "-a", "v1", "-m", f"contact {v['tagmsg']}")
    v["tagblob"] = kit.canary(f"{USERS}tagblob{rand(6)}")
    blob = r.blob(f"{v['tagblob']}/x\n".encode())
    r.git("tag", "-a", "inner", blob, "-m", "i")
    r.git("tag", "-a", "-f", "outer", "inner", "-m", "o")
    r.git("tag", "-d", "inner")
    v["tree"] = _mail(kit, "t.ree")
    tblob = r.blob(f"{v['tree']}\n".encode())
    tree_id = r.git("mktree", stdin=f"100644 blob {tblob}\tinside.txt\n".encode())
    r.git("tag", "-a", "treetag", tree_id, "-m", "t")
    v["path"] = kit.canary(f"jane.doe{AT}acme-corp.dev")
    sha["cpath"] = r.commit("path", {f"docs/{v['path']}.md": "x\n"})
    v["bin"] = kit.canary(f"{USERS}binuser{rand(4)}")
    sha["cbin"] = r.commit("bin", {"img/blob.bin": b"\x00\x01\x02" + f"{v['bin']}/x".encode() + b"\x00"})
    v["dup"] = _mail(kit, "d.up")
    sha["dupx"] = r.commit("dup x", {"dup.txt": f"{v['dup']}\n"})
    r.commit("dup y", {"dup.txt": f"{v['dup']}\nmore\n"})
    r.commit("dup z", {"dup.txt": f"{v['dup']}\n"})
    r.commit("pipe", {"pipe": "p\n"})  # tracked, replaced by a FIFO below
    r.index_add("160000", sha["c1"], "vendor/sub")
    r.git("commit", "-q", "-m", "gitlink")
    # Working tree only: untracked, ignored, symlinks, FIFO, large file.
    v["wt"] = _mail(kit, "w.tree")
    r.write("scratch/todo.txt", f"{v['wt']}\n")
    v["ign"] = _mail(kit, "i.gnored")
    r.write("ignored.txt", f"{v['ign']}\n")
    v["out"] = _mail(kit, "o.utside")
    (kit.tmp / "outside").mkdir()
    (kit.tmp / "outside" / "secret.txt").write_text(f"{v['out']}\n")
    os.symlink("../outside/secret.txt", r.path / "link_out")
    os.symlink(f"{USERS}someone/x", r.path / "link_users")
    (r.path / "pipe").unlink()
    os.mkfifo(r.path / "pipe")
    v["big"] = _mail(kit, "b.ig")
    r.write("big.txt", b"a" * (5 * 1024 * 1024 + 1 - 40) + f"\n{v['big']}\n".encode().ljust(40, b"z"))
    w.deny.write_text(f"# people\n{v['name']}\n")
    return w


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return _build(Kit(tmp_path_factory.mktemp("hyg")))


@pytest.fixture(scope="module")
def full(world: World) -> Run:
    return world.kit.run(
        "--repo",
        str(world.repo.path),
        "--deny-list",
        str(world.deny),
        env={"HC_OPENAI_API_KEY": world.v["env"]},
    )


@pytest.fixture(scope="module")
def plain(world: World) -> Run:
    return world.kit.run("--repo", str(world.repo.path), unset=("HC_OPENAI_API_KEY",))


def _h(run: Run, path: str) -> list[Found]:
    """History findings only (a tracked file is also found again in the working tree)."""
    return [f for f in run.at(path) if f.where != "worktree"]


def _one(run: Run, path: str, rule: str) -> list[str]:
    return [f"{f.where}:{f.line}" for f in _h(run, path) if f.rule == rule]


def test_exit_code_with_findings(full: Run) -> None:
    assert full.code == 1


def test_deleted_key_found_at_its_commit(full: Run, world: World) -> None:
    [f] = full.at("src/a.py")
    assert (f.rule, f.where, f.line, f.head) == ("secret.key", world.sha["c1"][:12], 3, False)


def test_vendor_and_underscore_keys(full: Run, world: World) -> None:
    assert _one(full, "config/x.toml", "secret.key") == [f"{world.sha['c3'][:12]}:2"]
    assert [(f.rule, f.where) for f in _h(full, "env.sample")] == [("secret.key", world.sha["c4"][:12])]


def test_url_credentials(full: Run, world: World) -> None:
    assert [(f.rule, f.line) for f in _h(full, "deploy/db.txt")] == [("secret.key", 1)]


def test_assignments(full: Run, world: World) -> None:
    assert [(f.rule, f.line) for f in _h(full, "conf/a.ini")] == [("secret.assign", 1)]
    [f] = _h(full, "conf/b.ini")
    assert f.rule == "secret.assign"
    assert f.fp == report.fp("secret.assign", world.v["ppw"])  # the whole punctuated value


def test_env_value(full: Run, plain: Run, world: World) -> None:
    assert _one(full, "data/fixture.txt", "secret.env") == [f"{world.sha['c7'][:12]}:1"]
    assert plain.at("data/fixture.txt") == []


def test_emails_and_noreply_substring(full: Run, world: World) -> None:
    assert _one(full, "docs/team.md", "pii.email") == [f"{world.sha['c8'][:12]}:{n}" for n in (1, 2)]


def test_metadata(full: Run, world: World) -> None:
    assert [f.where for f in full.at("@author")] == [world.sha["c9"][:12]]
    assert [f.where for f in full.at("@message") if f.rule == "pii.email"] == [world.sha["c10"][:12]]
    assert [f.where for f in full.at("@mergetag")] == [world.sha["mt"][:12]]


def test_local_paths(full: Run, world: World) -> None:
    assert _one(full, "notes.md", "path.local") == [f"{world.sha['c11'][:12]}:{n}" for n in (1, 2)]


def test_names_with_and_without_deny_list(full: Run, plain: Run, world: World) -> None:
    assert _one(full, "people.txt", "pii.name") == [f"{world.sha['c12'][:12]}:1"]
    assert plain.at("people.txt") == []
    assert "names: skipped (no deny list at ~/.config/handcuffs/hygiene-deny.txt)" in plain.out
    assert plain.code == 1


def test_reach(full: Run, world: World) -> None:
    assert [f.where for f in _h(full, "side.txt")] == [world.sha["side"][:12]]
    assert [f.where for f in _h(full, "evil.txt")] == [world.sha["merge"][:12]]
    tag = [f for f in full.at("@tag") if f.rule == "pii.email"]
    assert len(tag) == 1
    assert [f.rule for f in full.at("@tag-blob")] == ["path.local"]
    assert [f.rule for f in full.at("inside.txt")] == ["pii.email"]
    assert [(f.where, f.rule) for f in full.at("scratch/todo.txt")] == [("worktree", "pii.email")]
    assert full.at("ignored.txt") == []


def test_gitlink_skipped_and_counted(full: Run) -> None:
    assert "1 gitlinks skipped" in full.out


def test_path_itself_is_scanned_and_masked(full: Run, world: World) -> None:
    hits = full.at("docs/[redacted].md")
    assert {(f.where, f.line) for f in hits} == {(world.sha["cpath"][:12], 0), ("worktree", 0)}
    assert all(f.head for f in hits if f.where != "worktree")


def test_binary_blob(full: Run, world: World) -> None:
    assert _one(full, "img/blob.bin", "path.local") == [f"{world.sha['cbin'][:12]}:1"]


def test_same_value_reported_once_at_first_commit(full: Run, world: World) -> None:
    fp = report.fp("pii.email", world.v["dup"])
    assert [(f.where, f.path) for f in full.findings() if f.fp == fp and f.where != "worktree"] == [
        (world.sha["dupx"][:12], "dup.txt")
    ]


def test_worktree_reads(full: Run, world: World) -> None:
    out_fp = report.fp("pii.email", world.v["out"])
    big_fp = report.fp("pii.email", world.v["big"])
    assert all(f.fp not in (out_fp, big_fp) for f in full.findings())
    assert [f.rule for f in full.at("link_out")] == []
    assert [(f.rule, f.line) for f in full.at("link_users")] == [("path.local", 1)]
    assert [(f.rule, f.where) for f in full.at("big.txt")] == [("scan.large", "worktree")]
    assert "(1 not regular)" in full.out
