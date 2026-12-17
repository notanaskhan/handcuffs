"""F174 performance guard (contract §1.6 and "Performance bound"): a constant number of git processes,
each blob requested once, large blobs never requested, and a small scale run under 5 s."""

import subprocess
import time
from pathlib import Path

import pytest

from hc.cli.hygiene import gitproc
from unit.hygiene.hygiene_kit import NOREPLY, Kit, Repo


def _fast_import(r: Repo, commits: int, files: int = 50, size: int = 3000) -> None:
    chunks: list[bytes] = []
    for i in range(commits):
        body = (f"commit {i} " * (size // 12)).encode()[:size]
        msg = f"c{i}".encode()
        chunks.append(b"commit refs/heads/main\n")
        chunks.append(f"mark :{i + 1}\ncommitter T <{NOREPLY}> {1700000000 + i} +0000\n".encode())
        chunks.append(f"data {len(msg)}\n".encode() + msg + b"\n")
        if i:
            chunks.append(f"from :{i}\n".encode())
        chunks.append(f"M 100644 inline f{i % files}.txt\ndata {len(body)}\n".encode() + body + b"\n")
    subprocess.run(
        ["git", "fast-import", "--quiet"], cwd=r.path, env=r.env, input=b"".join(chunks), check=True
    )
    r.git("reset", "-q", "--hard", "main")


def _spawns(kit: Kit, r: Repo) -> tuple[int, int]:
    gitproc.STATS["spawns"] = 0
    gitproc.REQUESTED.clear()
    run = kit.run("--repo", str(r.path))
    assert run.code == 0
    return gitproc.STATS["spawns"], max(gitproc.REQUESTED.values(), default=1)


@pytest.mark.timing
@pytest.mark.parametrize("commits", [3, 300])
def test_constant_processes_and_one_request_per_object(tmp_path: Path, commits: int) -> None:
    kit = Kit(tmp_path)
    r = kit.repo()
    _fast_import(r, commits)
    started = time.monotonic()
    spawns, most = _spawns(kit, r)
    assert spawns == gitproc.GIT_PROCESSES == 7
    assert most == 1
    assert time.monotonic() - started < 5.0


def test_large_blob_never_requested(tmp_path: Path) -> None:
    kit = Kit(tmp_path)
    r = kit.repo()
    r.commit("big", {"big.bin": b"z" * (gitproc.MAX_BLOB + 1)})
    big = r.git("rev-parse", "HEAD:big.bin")
    r.git("rm", "-q", "big.bin")
    r.git("commit", "-q", "-m", "drop")
    gitproc.REQUESTED.clear()
    run = kit.run("--repo", str(r.path))
    assert run.code == 1
    assert [f.rule for f in run.at("big.bin")] == ["scan.large"]
    assert big not in gitproc.REQUESTED
