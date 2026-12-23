"""Live harness e2e_fake: `hc run --live --harness-confirm` with the real BrainServer, a fake spawner and the
fake arming client of the F183 suite. Offline; nothing is posted. The attestation reads a fake Probe: refused
means exit 18 with nothing spawned and the phrase never asked; attested means the same arm handshake as a
typed phrase, and the phrase is still never asked."""

import asyncio
import io
import os
from dataclasses import dataclass
from pathlib import Path

import pytest

from e2e.support import FakeSpawner
from e2e.test_run_cli_live_confirm import Client
from hc.cli import harness_vm
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Text
from hc.session import live_text
from hc.session import run_text as text
from hc.session.run_once import RunSettings
from unit.session.pty_support import close_pty, open_pty

pytestmark = pytest.mark.asyncio
HOSTS = frozenset({"com.apple.Terminal"})


@dataclass
class Run:
    code: int
    out: str
    err: str
    client: Client
    spawner: FakeSpawner
    phrase_asked: int


@pytest.fixture
def client_bin(tmp_path: Path) -> Path:
    path = tmp_path / "bin" / "hc-client"
    path.parent.mkdir()
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


def marker(tmp_path: Path) -> str:
    folder = tmp_path / "db"
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    path = folder / "handcuffs-harness-vm"
    path.write_bytes(harness_vm.MARKER_TEXT)
    path.chmod(0o644)
    return str(path)


def probe(tmp_path: Path, *, env: str | None = "1", hypervisor: bool | None = True) -> harness_vm.Probe:
    return harness_vm.Probe(
        env={} if env is None else {harness_vm.ENV_NAME: env},
        hypervisor=lambda: hypervisor,
        marker=marker(tmp_path),
        owner_uid=os.getuid(),
    )


async def run(short_tmp: Path, tmp_path: Path, client_bin: Path, attest: harness_vm.Probe) -> Run:
    fake = Client()
    spawner = FakeSpawner(fake)
    asked: list[str] = []

    def phrase(prompt: str) -> str:
        asked.append(prompt)
        return "accepted"

    pty = open_pty()
    cfg = RunConfig(
        run_dir=short_tmp / "run",
        timing_dir=tmp_path / "logs",
        client=client_bin,
        spawn=spawner,
        clock=FakeClock(),
        base_env={"HOME": "/Users/nobody"},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        hello_timeout_s=2.0,
        host=lambda: HOSTS,
        settings=RunSettings(
            loop=False, provider=FakeProvider([Text('say "Done."\n')]), model="fake-model", reply_grace_s=1.0
        ),
        read_phrase=phrase,  # type: ignore[arg-type]
        prompter=pty.prompter(),
        confirm_clock=pty.clock,
        harness_probe=attest,
    )
    args = RunArgs("Say done", fake.app, live=True, harness_confirm=True)
    try:
        code = await asyncio.wait_for(run_task(args, cfg), 10)
    finally:
        close_pty(pty)
    out, err = cfg.stdout.getvalue(), cfg.stderr.getvalue()  # type: ignore[attr-defined]
    return Run(code, out, err, fake, spawner, len(asked))


@pytest.mark.parametrize("bad", ["no_env", "env_not_1", "bare_metal", "unknown_kernel", "no_marker"])
async def test_refused_outside_a_harness_vm(
    short_tmp: Path, tmp_path: Path, client_bin: Path, bad: str
) -> None:
    attest = {
        "no_env": lambda: probe(tmp_path, env=None),
        "env_not_1": lambda: probe(tmp_path, env="true"),
        "bare_metal": lambda: probe(tmp_path, hypervisor=False),
        "unknown_kernel": lambda: probe(tmp_path, hypervisor=None),
        "no_marker": lambda: harness_vm.Probe(
            env={harness_vm.ENV_NAME: "1"},
            hypervisor=lambda: True,
            marker=str(tmp_path / "absent"),
            owner_uid=os.getuid(),
        ),
    }[bad]()
    result = await run(short_tmp, tmp_path, client_bin, attest)
    assert (result.code, result.out, result.err) == (text.EXIT_HARNESS, "", harness_vm.REFUSED + "\n")
    assert result.spawner.children == [] and result.phrase_asked == 0


async def test_real_machine_probe_refuses_here(
    short_tmp: Path, tmp_path: Path, client_bin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default Probe reads this machine: even with the env var set, no root-owned marker, so refused."""
    monkeypatch.setenv(harness_vm.ENV_NAME, "1")
    result = await run(short_tmp, tmp_path, client_bin, harness_vm.Probe(marker=str(tmp_path / "absent")))
    assert result.code == text.EXIT_HARNESS and result.spawner.children == []


async def test_attested_arms_through_the_same_handshake(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    result = await run(short_tmp, tmp_path, client_bin, probe(tmp_path))
    assert result.code == 0, result.err
    assert result.phrase_asked == 0
    assert result.err.splitlines()[0] == harness_vm.ACCEPTED
    assert result.client.types()[0] == "arm"  # the client still has to confirm Live
    assert result.out.splitlines()[0] == live_text.header("cli", "com.google.Chrome")


async def test_attested_but_client_refuses_rehearses(
    short_tmp: Path, tmp_path: Path, client_bin: Path
) -> None:
    fake_refuses = Client(arm="refused")
    spawner = FakeSpawner(fake_refuses)
    pty = open_pty()
    cfg = RunConfig(
        run_dir=short_tmp / "run",
        timing_dir=tmp_path / "logs",
        client=client_bin,
        spawn=spawner,
        clock=FakeClock(),
        base_env={"HOME": "/Users/nobody"},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        hello_timeout_s=2.0,
        host=lambda: HOSTS,
        settings=RunSettings(
            loop=False, provider=FakeProvider([Text('say "Done."\n')]), model="fake-model", reply_grace_s=1.0
        ),
        prompter=pty.prompter(),
        confirm_clock=pty.clock,
        harness_probe=probe(tmp_path),
    )
    try:
        code = await asyncio.wait_for(
            run_task(RunArgs("Say done", fake_refuses.app, live=True, harness_confirm=True), cfg), 10
        )
    finally:
        close_pty(pty)
    out = cfg.stdout.getvalue()  # type: ignore[attr-defined]
    assert code == 0 and out.splitlines()[0] == text.header("cli", "com.google.Chrome")  # Rehearsal header
