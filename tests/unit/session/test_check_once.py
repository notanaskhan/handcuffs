"""F089: `hc check` (contract section 4; rev 2 items 10, 11, 14; feature test step 3). FakeProviders on a
FakeClock, MockTransport for lookups, and one test against the offline guard itself."""

import asyncio
import json
import socket
from pathlib import Path
from typing import Any

import pytest

from hc.core.clock import FakeClock
from hc.providers.base import ProviderRequest
from hc.providers.check_cache import CheckCache, key_for
from hc.providers.fake import FakeProvider, Text
from hc.providers.routing import load_routing
from hc.session import check_once
from hc.session.check_once import CheckConfig, check_models
from unit.providers.check_helpers import (
    DUMMY_KEY,
    KEY_ENVS,
    Recorder,
    advancing_sleep,
    anthropic_caps,
    json_reply,
    mock_client,
    source,
)
from unit.providers.routing_helpers import write

NOW = 1_800_000_000.0
ROUTING = """
[planner]
provider = "anthropic"
model = "fake-claude-model"

[decisions]
provider = "ollama"
model = "llama3.2:3b"
"""
REPLIES = {("GET", "/v1/models/fake-claude-model"): json_reply(anthropic_caps(True)),
           ("POST", "/api/show"): json_reply({"capabilities": ["completion"]})}  # fmt: skip


@pytest.fixture(autouse=True)
def dummy_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for env in KEY_ENVS.values():
        monkeypatch.setenv(env, DUMMY_KEY)


class Out:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def __call__(self, line: str) -> None:
        self.lines.append(line)


def setup(tmp: Path, providers: dict[str, Any] | None, clock: FakeClock, rec: Recorder | None = None,
          routing: str = ROUTING) -> tuple[CheckConfig, Out, Out]:  # fmt: skip
    (tmp / "cfg").mkdir(mode=0o700, exist_ok=True)
    out, err = Out(), Out()
    cfg = CheckConfig(clock=clock, out=out, err=err, now=lambda: NOW, cache_dir=tmp / "handcuffs",
                      timing_dir=tmp / "logs", routing_path=write(tmp / "cfg", routing), providers=providers,
                      clients=source(mock_client(rec)) if rec is not None else None)  # fmt: skip
    return cfg, out, err


def fakes(clock: FakeClock, planner_s: float, decisions_s: float) -> dict[str, Any]:
    sleep = advancing_sleep(clock)
    return {"planner": FakeProvider([Text("ok", delay_s=planner_s)], sleep=sleep, name="anthropic"),
            "decisions": FakeProvider([Text("ok", delay_s=decisions_s)], sleep=sleep,
                                      name="ollama")}  # fmt: skip


def test_table_warnings_and_cache(tmp_path: Path) -> None:
    clock = FakeClock()
    cfg, out, err = setup(tmp_path, fakes(clock, 5.0, 0.2), clock, Recorder(dict(REPLIES)))
    assert asyncio.run(check_models(cfg)) == 0
    assert err.lines == []
    assert out.lines == [
        "hc check sends a short fixed latency check and a model-info request to api.anthropic.com: no task, "
        "screen text or screenshots.",
        "planner: anthropic fake-claude-model | images: yes (provider metadata) | first token 5.0 s, "
        "total 5.0 s",
        "decisions: ollama llama3.2:3b | images: no (provider metadata) | first token 0.2 s, total 0.2 s",
        "speech: on device",
        "hc: slow model: planner (anthropic fake-claude-model) took 5.0 s to the first token and 5.0 s "
        "in total on its last check; each step will take at least 5.0 s, over the 3.5 s target.",
    ]
    cache = CheckCache(tmp_path / "handcuffs", now=lambda: NOW)
    planner = load_routing(cfg.routing_path).route("planner")
    key = key_for(planner)  # type: ignore[arg-type]
    assert key is not None
    assert cache.image(key) is True
    latency = cache.latency(key)
    assert latency is not None and latency.total_ms == 5000.0


def test_unknown_and_config_verdicts_and_no_decisions(tmp_path: Path) -> None:
    clock = FakeClock()
    routing = '[planner]\nprovider = "gemini"\nmodel = "fake-gemini-model"\n'
    providers = {
        "planner": FakeProvider([Text("ok", delay_s=0.3)], sleep=advancing_sleep(clock), name="gemini")
    }
    cfg, out, _ = setup(tmp_path, providers, clock, Recorder(), routing)
    assert asyncio.run(check_models(cfg)) == 0
    assert out.lines[1:] == [
        "planner: gemini fake-gemini-model | images: unknown, counts as no | first token 0.3 s, total 0.3 s",
        "decisions: heuristics only (no model)",
        "speech: on device",
    ]
    routing += "vision = true\n"
    cfg, out, _ = setup(tmp_path, providers, clock, Recorder(), routing)
    asyncio.run(check_models(cfg))
    assert "images: yes (routing.toml)" in out.lines[1]


def test_routing_error_is_exit_9(tmp_path: Path) -> None:
    clock = FakeClock()
    cfg, out, err = setup(tmp_path, None, clock, None, '[planner]\nprovider = "nope"\nmodel = "m"\n')
    assert asyncio.run(check_models(cfg)) == 9
    assert out.lines == [] and err.lines and err.lines[0].startswith("hc: ")


def test_disclosure_comes_before_any_network(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock()
    order: list[str] = []
    rec = Recorder({k: (lambda r, v=v: (order.append("lookup"), v)[1]) for k, v in REPLIES.items()})
    cfg, _, _ = setup(tmp_path, fakes(clock, 0.1, 0.1), clock, rec)
    real_out = cfg.out

    def spy(line: str) -> None:
        order.append("out")
        real_out(line)

    cfg.out = spy
    asyncio.run(check_models(cfg))
    assert order[0] == "out" and "lookup" in order


def test_warm_comes_before_the_probe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = FakeClock()
    order: list[str] = []

    async def warm(pool: Any, job: str, agent: Any, timing: Any) -> None:
        order.append(f"warm {job}")

    async def probe(provider: Any, model: str, **_: Any) -> Any:
        order.append(f"probe {model}")
        from hc.providers.probe import ProbeResult

        return ProbeResult("ok", 1.0, 1.0)

    monkeypatch.setattr(check_once, "_warm", warm)
    monkeypatch.setattr(check_once, "probe_latency", probe)
    cfg, _, _ = setup(tmp_path, None, clock, Recorder(dict(REPLIES)))
    assert asyncio.run(check_models(cfg)) == 0
    assert order == ["warm planner", "probe fake-claude-model", "warm decisions", "probe llama3.2:3b"]


def test_interrupt_writes_no_cache_and_leaves_no_temp(tmp_path: Path) -> None:
    clock = FakeClock()

    class Interrupt(FakeProvider):
        async def stream(self, request: ProviderRequest) -> Any:  # type: ignore[override]
            raise KeyboardInterrupt
            yield

    providers = {
        "planner": FakeProvider([Text("ok")], name="anthropic"),
        "decisions": Interrupt([], name="ollama"),
    }
    cfg, _, _ = setup(tmp_path, providers, clock, Recorder(dict(REPLIES)))
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(check_models(cfg))
    cache_dir = tmp_path / "handcuffs"
    assert not cache_dir.exists() or list(cache_dir.iterdir()) == []


def test_probe_never_reaches_the_network_offline_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Feature test step 3: a real Router and real pooled clients, no MockTransport. The offline guard's
    resolver refuses every lookup; the probe and the metadata lookup both end without a byte sent."""
    calls: list[tuple[Any, ...]] = []
    refused: list[BaseException] = []
    guard = socket.getaddrinfo

    def recording(*args: Any, **kwargs: Any) -> Any:
        calls.append(args[:2])
        try:
            return guard(*args, **kwargs)
        except BaseException as err:
            refused.append(err)
            raise

    monkeypatch.setattr(socket, "getaddrinfo", recording)
    clock = FakeClock()
    cfg, out, _ = setup(
        tmp_path, None, clock, None, '[planner]\nprovider = "anthropic"\nmodel = "fake-claude-model"\n'
    )
    assert asyncio.run(asyncio.wait_for(check_models(cfg), 20)) == 0
    assert "images: unknown, counts as no | latency check failed" in out.lines[1]
    assert calls and len(refused) == len(calls)
    assert all(type(err).__name__ == "OfflineError" for err in refused)
    spans = [
        json.loads(line) for f in (tmp_path / "logs").glob("*.jsonl") for line in f.read_text().splitlines()
    ]
    assert [s["outcome"] for s in spans if s["span"] == "probe"] == ["error"]


def test_no_key_or_key_env_in_output_or_cache(tmp_path: Path) -> None:
    clock = FakeClock()
    cfg, out, err = setup(tmp_path, fakes(clock, 0.1, 0.1), clock, Recorder(dict(REPLIES)))
    asyncio.run(check_models(cfg))
    raw = (tmp_path / "handcuffs" / "model-checks.json").read_text()
    for text in ("\n".join(out.lines + err.lines), raw):
        assert DUMMY_KEY not in text
        assert KEY_ENVS["anthropic"] not in text


def test_hc_check_with_an_encoded_base_path_exits_normally(tmp_path: Path) -> None:
    clock = FakeClock()
    routing = ('[planner]\nprovider = "anthropic"\nmodel = "fake-claude-model"\n'
               'base_url = "https://api.anthropic.com/a%3Fb"\n')  # fmt: skip
    providers = {"planner": FakeProvider([Text("ok")], name="anthropic")}
    cfg, out, _ = setup(tmp_path, providers, clock, Recorder(dict(REPLIES)), routing)
    assert asyncio.run(check_models(cfg)) == 0
    assert "images: unknown, counts as no" in out.lines[1]
