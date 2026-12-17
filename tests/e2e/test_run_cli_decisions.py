"""F092 e2e_fake: `hc run` with a decisions model injected through the session config (RunSettings), the
real BrainServer, a fake spawner and FakeClient. The risk check runs in gate stage 4 for every non-exempt
line; its spans reach the real timing log with no content; nothing is posted."""

import asyncio
import io
import json
from pathlib import Path

import pytest

from e2e.support import FakeSpawner
from e2e.test_run_cli import HOSTS, THREE, client_bin, recorder, spans  # noqa: F401  # fixture re-export
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider
from hc.session.run_once import RunSettings
from unit.decide.check_support import CountingProvider, answering


async def run_with(
    short_tmp: Path, tmp_path: Path, client: Path, decisions: CountingProvider
) -> tuple[int, str]:
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client,
                    spawn=FakeSpawner(recorder), clock=FakeClock(), base_env={"HOME": "/Users/nobody"},
                    stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    language=lambda: "en",
                    settings=RunSettings(provider=FakeProvider(THREE), model="fake-model", reply_grace_s=1.0,
                                         decisions_provider=decisions,
                                         decisions_model="fake-decider"))  # fmt: skip
    code = await asyncio.wait_for(run_task(RunArgs("Add bread CANARY-F092", "Notes", False), cfg), 20)
    return code, cfg.stdout.getvalue()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_the_cli_routes_the_decisions_model_into_the_gate(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    decisions = answering("ask")
    code, out = await run_with(short_tmp, tmp_path, client_bin, decisions)
    assert code == 0, out
    records = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    assert [r["verb"] for r in records] == ["tap", "put", "say"]
    assert ["risk.model_ask" in r["rule_ids"] for r in records] == [True, True, False]  # say is exempt
    assert decisions.calls == 2 and all("CANARY-F092" not in r.prompt for r in decisions.requests)
    logged = spans(tmp_path)
    assert [s["outcome"] for s in logged if s["span"] == "decision"] == ["ask", "ask"]
    assert "CANARY-F092" not in json.dumps(logged)
