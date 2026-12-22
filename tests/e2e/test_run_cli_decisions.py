"""F092 e2e_fake: `hc run` with a decisions model injected through the session config (RunSettings), the
real BrainServer, a fake spawner and FakeClient. The risk check's model runs for every non-exempt
line that already holds a card (F187); its spans reach the real timing log with no content; nothing is
posted."""

import asyncio
import io
import json
from pathlib import Path

import pytest

from e2e.support import FakeSpawner
from e2e.test_run_cli import HOSTS, client_bin, recorder, spans  # noqa: F401  # fixture re-export
from hc.cli.run_cmd import RunArgs, RunConfig, run_task
from hc.core.clock import FakeClock
from hc.providers.fake import FakeProvider, Report, Text
from hc.session.run_once import RunSettings
from hc.telemetry.usage import Usage
from unit.decide.check_support import CountingProvider, answering

# ADR 0067: these tests exercise the relaxed classes (delete, quit, high-risk apps, select-all-erase) as
# the asking action, so every confirm.toml [asks] switch is on; the shipped policy is test_autonomy_policy.py.
pytestmark = pytest.mark.asks_on


# F187 (ADR 0055 § 5): only a one-tap action reaches the decisions model. keys cmd+q is one tap
# (always_confirm.quit); the put just runs and asks nothing; say is exempt.
THREE = [Text("keys cmd+q\n"), Text('put e7 "bread" at end\n'), Text('say "Added bread."\n')]


async def run_with(
    short_tmp: Path, tmp_path: Path, client: Path, decisions: CountingProvider
) -> tuple[int, str]:
    cfg = RunConfig(run_dir=short_tmp / "run", timing_dir=tmp_path / "logs", client=client,
                    spawn=FakeSpawner(recorder), clock=FakeClock(), base_env={"HOME": "/Users/nobody"},
                    stdout=io.StringIO(), stderr=io.StringIO(), hello_timeout_s=2.0, host=lambda: HOSTS,
                    settings=RunSettings(loop=False,
                                         provider=FakeProvider(THREE), model="fake-model", reply_grace_s=1.0,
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
    assert [r["verb"] for r in records] == ["keys", "put", "say"]
    assert ["risk.model_ask" in r["rule_ids"] for r in records] == [True, False, False]  # put just runs
    assert decisions.calls == 1 and all("CANARY-F092" not in r.prompt for r in decisions.requests)
    logged = spans(tmp_path)
    assert [s["outcome"] for s in logged if s["span"] == "decision"] == ["ask"]
    assert "CANARY-F092" not in json.dumps(logged)


@pytest.mark.asyncio
async def test_the_cli_books_one_decision_cost_span_per_decisions_request(
    short_tmp: Path,
    tmp_path: Path,
    client_bin: Path,  # noqa: F811
) -> None:
    """F151: every decisions-model call reaches the timing log as a content-free `decision_cost` span, and
    the running estimate line counts it (unknown here: the fake models have no price, never $0)."""
    decisions = CountingProvider([Text("ask"), Report(Usage(100, 2))])
    code, out = await run_with(short_tmp, tmp_path, client_bin, decisions)
    assert code == 0, out
    logged = spans(tmp_path)
    booked = [s for s in logged if s["span"] == "decision_cost"]
    assert len(booked) == decisions.calls == 1  # F187: the one-tap line only
    risk = [s for s in logged if s["span"] == "decision"]
    assert [s["action"] for s in booked] == [s["action"] for s in risk]
    for s in booked:
        assert (s["agent"], s["app"], s["ms"], s["in_tokens"], s["out_tokens"]) == (
            "agt_cli",
            "com.apple.Notes",
            0,
            100,
            2,
        )
        assert s["turn"] and s["approx"] is False and "cost_musd" not in s
    (line,) = [x for x in out.splitlines() if "cost estimate" in x]
    assert "unknown" in line and "$0" not in line
    assert "CANARY-F092" not in json.dumps(logged) and "CANARY-F092" not in line
