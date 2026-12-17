"""F089: image-support verdicts and refusing vision jobs (contract sections 1 and 3; rev 2 items 10, 12, 13).
Fakes and MockTransport only. Unknown counts as not supported (fail closed)."""

import asyncio
import dataclasses
from contextlib import aclosing
from pathlib import Path
from typing import Any

import httpx
import pytest

from hc.core.clock import FakeClock
from hc.core.ids import AgentId, TurnId
from hc.core.refs import AppRef
from hc.providers import capabilities as caps_module
from hc.providers import http_common
from hc.providers.base import PNG_MAGIC, ProviderRequest
from hc.providers.capabilities import Capabilities, ImageSupport, VisionRefused, configured
from hc.providers.check_cache import CheckCache, key_for
from hc.providers.fake import FakeProvider, Text
from hc.providers.routing import RoutingError
from hc.providers.run import stream_turn
from unit.providers.check_helpers import (
    DUMMY_KEY,
    KEY_ENVS,
    Recorder,
    anthropic_caps,
    config,
    json_reply,
    mock_client,
    source,
)
from unit.providers.routing_helpers import load

PNG = PNG_MAGIC + b"\x00" * 16
ANTHROPIC_PATH = ("GET", "/v1/models/fake-claude-model")


@pytest.fixture(autouse=True)
def dummy_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for env in KEY_ENVS.values():
        monkeypatch.setenv(env, DUMMY_KEY)


def caps(cfg: Any, client: httpx.AsyncClient | None, cache: CheckCache | None = None) -> Capabilities:
    return Capabilities(cfg, clients=source(client), cache=cache)


def verdict(cfg: Any, rec: Recorder | None = None, job: str = "planner") -> ImageSupport:
    client = mock_client(rec) if rec is not None else None
    return asyncio.run(caps(cfg, client).image_support(job))


# --- routing.toml `vision` (rev 2 item 12) -------------------------------------------------------------


def test_vision_key_is_a_strict_bool(tmp_path: Path) -> None:
    base = '[planner]\nprovider = "gemini"\nmodel = "fake-gemini-model"\n'
    assert load(tmp_path, base + "vision = true\n").route("planner").vision is True  # type: ignore[union-attr]
    assert load(tmp_path, base + "vision = false\n").route("planner").vision is False  # type: ignore[union-attr]
    assert load(tmp_path, base).route("planner").vision is None  # type: ignore[union-attr]
    with pytest.raises(RoutingError, match=r"\[planner\] vision"):
        load(tmp_path, base + 'vision = "yes"\n')


def test_vision_key_allowed_on_decisions_not_stt(tmp_path: Path) -> None:
    planner = '[planner]\nprovider = "gemini"\nmodel = "fake-gemini-model"\n'
    got = load(tmp_path, planner + '[decisions]\nprovider = "ollama"\nmodel = "m"\nvision = false\n')
    assert got.route("decisions").vision is False  # type: ignore[union-attr]
    with pytest.raises(RoutingError, match=r"\[stt\]"):
        load(tmp_path, planner + '[stt]\nprovider = "on_device"\nvision = true\n')


# --- the verdict -----------------------------------------------------------------------------------------


def test_config_false_beats_provider_true_without_a_lookup() -> None:
    rec = Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(True))})
    got = verdict(config("anthropic", vision=False), rec)
    assert (got.supported, got.source) == (False, "config")
    assert rec.seen == []


def test_config_true_on_a_provider_without_metadata() -> None:
    got = verdict(config("gemini", vision=True), Recorder())
    assert (got.supported, got.source, got.provider, got.model) == (
        True,
        "config",
        "gemini",
        "fake-gemini-model",
    )


def test_provider_metadata_decides_when_no_override() -> None:
    yes = verdict(config("anthropic"), Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(True))}))
    no = verdict(config("anthropic"), Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(False))}))
    assert (yes.supported, yes.source) == (True, "provider")
    assert (no.supported, no.source) == (False, "provider")


@pytest.mark.parametrize("provider", ["openai", "gemini", "vllm"])
def test_unknown_is_not_supported(provider: str) -> None:
    got = verdict(config(provider), Recorder())
    assert (got.supported, got.source) == (False, "unknown")


def test_configured_only_reads_the_override() -> None:
    cfg = config("gemini", vision=True)
    got = configured("planner", cfg.route("planner"))  # type: ignore[arg-type]
    assert got is not None and got.supported
    assert configured("planner", config("gemini").route("planner")) is None  # type: ignore[arg-type]


def test_image_support_cannot_be_hand_made() -> None:
    with pytest.raises(TypeError):
        ImageSupport("planner", "anthropic", "m", True, "config")  # type: ignore[call-arg]
    got = verdict(config("gemini", vision=True), Recorder())
    with pytest.raises((TypeError, AttributeError)):
        dataclasses.replace(got, supported=False)  # type: ignore[type-var]
    with pytest.raises(AttributeError):
        got.supported = False  # type: ignore[misc]


# --- no pool, no client (rev 2 item 10) -------------------------------------------------------------------


def test_no_client_source_is_unknown() -> None:
    got = asyncio.run(Capabilities(config("anthropic"), clients=None, cache=None).image_support("planner"))
    assert (got.supported, got.source) == (False, "unknown")


def test_unchecked_client_is_unknown_and_no_ad_hoc_client(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[object] = []
    monkeypatch.setattr(http_common, "new_client", lambda *a, **k: made.append(1))
    rec = Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(True))})
    rogue = httpx.AsyncClient(transport=httpx.MockTransport(rec), trust_env=False)  # not pool-issued
    got = asyncio.run(caps(config("anthropic"), rogue).image_support("planner"))
    assert got.source == "unknown" and rec.seen == [] and made == []
    got = asyncio.run(caps(config("anthropic"), None).image_support("planner"))
    assert got.source == "unknown" and made == []


def test_client_source_that_raises_is_unknown() -> None:
    def closed(job: str, route: Any) -> httpx.AsyncClient:
        raise ValueError("the connection pool is closed")

    got = asyncio.run(Capabilities(config("anthropic"), clients=closed, cache=None).image_support("planner"))
    assert got.source == "unknown"


# --- lazy lookup: shared, cached (rev 2 item 13) ----------------------------------------------------------


def test_concurrent_callers_share_one_lookup() -> None:
    rec = Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(True))})
    capabilities = caps(config("anthropic"), mock_client(rec))

    async def both() -> tuple[ImageSupport, ImageSupport]:
        first, second = await asyncio.gather(capabilities.ensure_vision("planner"),
                                             capabilities.ensure_vision("planner"))  # fmt: skip
        return first, second

    first, second = asyncio.run(both())
    assert first.supported and second.supported
    assert len(rec.seen) == 1


def test_lazy_lookup_writes_a_definite_verdict_to_the_cache(tmp_path: Path) -> None:
    cfg = config("anthropic")
    cache = CheckCache(tmp_path / "handcuffs", now=lambda: 1_000_000.0)
    rec = Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(True))})
    asyncio.run(caps(cfg, mock_client(rec), cache).image_support("planner"))
    assert cache.image(key_for(cfg.route("planner"))) is True  # type: ignore[arg-type]
    again = Recorder()
    got = asyncio.run(caps(cfg, mock_client(again), cache).image_support("planner"))
    assert (got.supported, got.source) == (True, "provider") and again.seen == []


def test_unknown_is_never_cached(tmp_path: Path) -> None:
    cfg = config("gemini")
    cache = CheckCache(tmp_path / "handcuffs", now=lambda: 1_000_000.0)
    asyncio.run(caps(cfg, mock_client(Recorder()), cache).image_support("planner"))
    assert cache.image(key_for(cfg.route("planner"))) is None  # type: ignore[arg-type]
    assert not (tmp_path / "handcuffs" / "model-checks.json").exists()


def test_config_false_beats_a_fresh_cached_supported(tmp_path: Path) -> None:
    cache = CheckCache(tmp_path / "handcuffs", now=lambda: 1_000_000.0)
    key = key_for(config("anthropic").route("planner"))  # type: ignore[arg-type]
    assert key is not None and cache.save(images={key: True})
    rec = Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(True))})
    got = asyncio.run(
        caps(config("anthropic", vision=False), mock_client(rec), cache).image_support("planner")
    )
    assert (got.supported, got.source) == (False, "config") and rec.seen == []


def test_lookup_goes_only_to_the_jobs_own_host() -> None:
    cfg = config("anthropic", decisions={"provider": "ollama", "model": "llama3.2:3b"})
    rec = Recorder({("POST", "/api/show"): json_reply({"capabilities": ["vision"]})})
    got = asyncio.run(caps(cfg, mock_client(rec)).image_support("decisions"))
    assert got.supported
    assert [r.url.host for r in rec.seen] == ["localhost"]


def test_lookup_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(caps_module.metadata, "LOOKUP_TIMEOUT_S", 0.05)

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return json_reply(anthropic_caps(True))

    client = ClientPoolClient(slow)
    got = asyncio.run(caps(config("anthropic"), client).image_support("planner"))
    assert got.source == "unknown"


def ClientPoolClient(handler: Any) -> httpx.AsyncClient:
    from hc.providers.pool import ClientPool

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=False, trust_env=False
    )
    return ClientPool.register_for_tests(client)


# --- refusing (contract section 3; feature test step 1) ---------------------------------------------------


def test_text_only_model_vision_job_refused_with_message() -> None:
    capabilities = Capabilities(config("ollama", vision=False), clients=None, cache=None)
    with pytest.raises(VisionRefused) as info:
        asyncio.run(capabilities.ensure_vision("planner"))
    assert str(info.value) == (
        "vision refused: the planner model (ollama llama3.2:3b) is text-only (routing.toml vision = false)."
    )


def test_provider_text_only_message() -> None:
    rec = Recorder({("POST", "/api/show"): json_reply({"capabilities": ["completion"]})})
    with pytest.raises(VisionRefused) as info:
        asyncio.run(caps(config("ollama"), mock_client(rec)).ensure_vision("planner"))
    assert str(info.value) == (
        "vision refused: the planner model (ollama llama3.2:3b) is text-only (provider metadata)."
    )


def test_unknown_message() -> None:
    with pytest.raises(VisionRefused) as info:
        asyncio.run(caps(config("gemini"), mock_client(Recorder())).ensure_vision("planner"))
    assert str(info.value) == (
        "vision refused: the planner model (gemini fake-gemini-model) hasn't declared image support. "
        "If it takes images, set vision = true in [planner] in routing.toml."
    )


def test_vision_refused_is_not_a_provider_error() -> None:
    from hc.providers.base import ProviderError

    assert not issubclass(VisionRefused, ProviderError)


class Spans:
    def __init__(self) -> None:
        self.spans: list[dict[str, Any]] = []

    def span(self, **fields: Any) -> None:
        self.spans.append(fields)


def request(model: str = "fake-model", images: tuple[bytes, ...] = (PNG,)) -> ProviderRequest:
    return ProviderRequest(agent=AgentId("agt_cli"), turn=TurnId("trn_1"),
                           app=AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"), model=model,
                           system="s", prompt="p", max_output_tokens=8, images=images)  # fmt: skip


class Spy(FakeProvider):
    def __init__(self) -> None:
        super().__init__([Text("ok")], url_hash=URL_HASH)
        self.entered = 0

    def stream(self, request: ProviderRequest) -> Any:
        self.entered += 1
        return super().stream(request)


async def drain(provider: Any, req: ProviderRequest, support: ImageSupport | None, spans: Spans,
                job: str | None = "planner") -> list[str]:  # fmt: skip
    chunks = stream_turn(provider, req, timing=spans, clock=FakeClock(), first_chunk_timeout_s=1,
                         idle_timeout_s=1, image_support=support, job=job)  # fmt: skip
    async with aclosing(chunks):
        return [chunk.text async for chunk in chunks]


URL_HASH = "0123456789abcdef"


def fake_verdict(supported: bool, model: str = "fake-model", provider: str = "fake", url: str = URL_HASH,
                 job: str = "planner") -> ImageSupport:  # fmt: skip
    return caps_module._make(job, provider, model, url, supported, "config")


@pytest.mark.parametrize(
    "support",
    [
        None,
        fake_verdict(False),
        fake_verdict(True, model="other-model"),
        fake_verdict(True, provider="anthropic"),
        fake_verdict(True, url="fedcba9876543210"),  # same provider and model, another host (F089 security)
        fake_verdict(True, job="decisions"),  # a decisions verdict used for the planner job
    ],
)
def test_stream_turn_refuses_images_before_the_provider(support: ImageSupport | None) -> None:
    spy, spans = Spy(), Spans()
    with pytest.raises(VisionRefused):
        asyncio.run(drain(spy, request(), support, spans))
    assert spy.entered == 0 and spy.pulls == 0
    assert [(s["span"], s["outcome"]) for s in spans.spans] == [("inference", "refused")]


def test_stream_turn_passes_images_with_a_matching_verdict() -> None:
    spy, spans = Spy(), Spans()
    assert asyncio.run(drain(spy, request(), fake_verdict(True), spans)) == ["ok"]
    assert spy.entered == 1


def test_stream_turn_without_images_ignores_the_verdict() -> None:
    spy, spans = Spy(), Spans()
    assert asyncio.run(drain(spy, request(images=()), None, spans)) == ["ok"]
    assert asyncio.run(drain(Spy(), request(images=()), fake_verdict(False), spans)) == ["ok"]


def test_planner_verdict_refused_for_a_decisions_job() -> None:
    spy, spans = Spy(), Spans()
    with pytest.raises(VisionRefused):
        asyncio.run(drain(spy, request(), fake_verdict(True), spans, job="decisions"))
    assert spy.entered == 0


def test_images_need_a_job_and_a_provider_host() -> None:
    with pytest.raises(VisionRefused):
        asyncio.run(drain(Spy(), request(), fake_verdict(True), Spans(), job=None))
    hostless = FakeProvider([Text("ok")])  # no url_hash: can't be bound to a route
    with pytest.raises(VisionRefused):
        asyncio.run(drain(hostless, request(), fake_verdict(True), Spans()))


def test_verdict_carries_the_routes_url_hash_and_job() -> None:
    cfg = config("gemini", vision=True)
    got = verdict(cfg, Recorder())
    key = key_for(cfg.route("planner"))  # type: ignore[arg-type]
    assert key is not None and (got.url, got.job) == (key.url, "planner")


@pytest.mark.parametrize("provider", ["anthropic", "gemini", "openai", "ollama"])
def test_adapters_expose_the_same_url_hash_as_the_cache_key(provider: str) -> None:
    from hc.core.clock import FakeClock as Clock
    from hc.providers.routing import Router

    cfg = config(provider)
    adapter = Router(cfg, clock=Clock()).provider_for("planner")
    key = key_for(cfg.route("planner"))  # type: ignore[arg-type]
    assert key is not None and adapter.url_hash == key.url  # type: ignore[attr-defined]
