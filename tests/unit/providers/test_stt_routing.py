"""F095 section 1 and rev 2 items 1, 2, 4, 7, 8: `[stt]` routes (openai, whisper_cpp), host and key rules,
labels, the leaves-the-Mac flag, model vs speech destinations, and the Router's sealed SpeechRoute."""

from pathlib import Path

import httpx
import pytest

from hc.core import redact
from hc.core.clock import FakeClock
from hc.providers import routing_config
from hc.providers.pool import ClientPool
from hc.providers.routing import OnDeviceSTT, Router, SpeechRoute, load_router
from hc.providers.stt_openai import OpenAISttProvider, SttConfig
from unit.providers.routing_helpers import assert_no_values, load, write
from unit.providers.test_routing_config import PLANNER, job, refused

LOCAL_PLANNER = '[planner]\nprovider = "ollama"\nmodel = "llama3.2:3b"\n'
OPENAI_STT = '[stt]\nprovider = "openai"\nmodel = "whisper-1"\n'
WHISPER_STT = '[stt]\nprovider = "whisper_cpp"\nmodel = "ggml-base.en"\n'


def stt_of(tmp: Path, text: str) -> SttConfig:
    route = load(tmp, text).route("stt")
    assert route is not None and route.stt_config is not None and route.adapter_config is None
    return route.stt_config


def test_openai_defaults(tmp_path: Path) -> None:
    route = load(tmp_path, PLANNER + OPENAI_STT).route("stt")
    assert route is not None and route.provider_name == "openai" and route.model == "whisper-1"
    config = stt_of(tmp_path, PLANNER + OPENAI_STT)
    assert (config.base_url, config.key_env, config.path, config.language) == (
        "https://api.openai.com/v1", "HC_OPENAI_KEY", "audio/transcriptions", None)  # fmt: skip
    assert route.leaves_mac and not route.custom_host and route.host == "api.openai.com"


def test_whisper_cpp_defaults(tmp_path: Path) -> None:
    route = load(tmp_path, PLANNER + WHISPER_STT).route("stt")
    assert route is not None and route.stt_config is not None
    assert (route.stt_config.base_url, route.stt_config.key_env, route.stt_config.path) == (
        "http://127.0.0.1:8080", "HC_WHISPER_CPP_KEY", "inference")  # fmt: skip
    assert route.local and not route.leaves_mac and not route.custom_host


def test_all_settings(tmp_path: Path) -> None:
    text = PLANNER + job("stt", "whisper_cpp", model="m", base_url="http://localhost:9000/v1", language="de",
                         path="audio/transcriptions", connect_s=1, read_s=2, total_s=3, send_key_locally=True,
                         key_env="HC_WHISPER_CPP_HOME")  # fmt: skip
    config = stt_of(tmp_path, text)
    assert (config.language, config.path, config.connect_s, config.read_s, config.total_s) == (
        "de", "audio/transcriptions", 1, 2, 3)  # fmt: skip
    assert config.send_key_locally and config.key_env == "HC_WHISPER_CPP_HOME"


@pytest.mark.parametrize(("extra", "match"), [
    ({"base_url": "https://stt.example.com/v1"}, r"\[stt\] base_url: not the provider's usual host"),
    ({"base_url": "http://stt.example.com/v1", "allow_custom_host": True},
     r"\[stt\] base_url: must be https"),
    ({"language": "english"}, r"\[stt\] language: must be a two-letter ISO-639-1 code"),
    ({"language": "EN"}, r"\[stt\] language: must be a two-letter"),
    ({"language": 1}, r"\[stt\] language: must be a two-letter"),
    ({"path": "../x"}, r"\[stt\] path: must be audio/transcriptions or inference"),
    ({"path": "v1/audio/transcriptions"}, r"\[stt\] path: must be"),
    ({"vision": False}, r"\[stt\] has an unknown setting"),
    ({"prompt": "x"}, r"\[stt\] has an unknown setting"),
    ({"send_key_locally": True}, r"\[stt\] send_key_locally: only for whisper_cpp on a local host"),
    ({"key_env": "HC_ANTHROPIC_KEY"}, r"\[stt\] key_env: must be HC_OPENAI_"),
    ({"total_s": 0}, r"\[stt\] settings rejected by the openai adapter"),
])  # fmt: skip
def test_openai_stt_refusals(tmp_path: Path, extra: dict[str, object], match: str) -> None:
    refused(tmp_path, PLANNER + job("stt", "openai", model="whisper-1", **extra), match, "english", "../x")


def test_send_key_locally_refused_for_remote_whisper(tmp_path: Path) -> None:
    text = PLANNER + job("stt", "whisper_cpp", model="m", base_url="https://stt.example.com",
                         allow_custom_host=True, send_key_locally=True)  # fmt: skip
    refused(tmp_path, text, r"\[stt\] send_key_locally: only for whisper_cpp on a local host")


def test_remote_whisper_is_custom_and_leaves(tmp_path: Path) -> None:
    text = PLANNER + job("stt", "whisper_cpp", model="m", base_url="https://stt.example.com",
                         allow_custom_host=True)  # fmt: skip
    route = load(tmp_path, text).route("stt")
    assert route is not None and route.custom_host and route.leaves_mac and route.host == "stt.example.com"


# rev 2 item 7: every model provider stays refused in [stt]; the missing model is its own error.
@pytest.mark.parametrize("provider", ["anthropic", "gemini", "openrouter", "ollama", "lmstudio", "vllm",
                                      "nope",
                                      "apple", "fake", "OpenAI"])  # fmt: skip
def test_other_stt_providers_refused(tmp_path: Path, provider: str) -> None:
    refused(tmp_path, PLANNER + job("stt", provider, model="m"),
            r"\[stt\] provider: must be on_device, openai, whisper_cpp or deepgram")  # fmt: skip


@pytest.mark.parametrize("provider", ["openai", "whisper_cpp"])
def test_http_stt_needs_a_model(tmp_path: Path, provider: str) -> None:
    refused(tmp_path, PLANNER + job("stt", provider, model=None), r"\[stt\] model: required")


# rev 2 item 4: the "any local host" rule is [stt]-only.
def test_local_providers_unchanged(tmp_path: Path) -> None:
    assert frozenset({"ollama", "lmstudio", "vllm"}) == routing_config.LOCAL_PROVIDERS
    refused(tmp_path, job("planner", "whisper_cpp"), r"\[planner\] provider: must be one of")
    assert set(redact.KEY_PROVIDERS) == set(routing_config.CONFIG_CLASSES)


def test_whisper_key_values_are_known_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HC_WHISPER_CPP_KEY", "proxy-token-not-key-shaped")
    assert "proxy-token-not-key-shaped" in redact.key_env_values()
    assert redact.has_secret("the token proxy-token-not-key-shaped leaked")


@pytest.mark.parametrize(("text", "label"), [
    (LOCAL_PLANNER, "speech: local"),
    (LOCAL_PLANNER + WHISPER_STT, "speech: local (whisper_cpp)"),
    (LOCAL_PLANNER + OPENAI_STT, "speech: cloud (openai)"),
    (LOCAL_PLANNER + job("stt", "openai", model="w", base_url="https://stt.example.com/v1",
                         allow_custom_host=True),
     "speech: cloud (openai, custom host)"),
])  # fmt: skip
def test_speech_labels(tmp_path: Path, text: str, label: str) -> None:
    router = load_router(write(tmp_path, text), clock=FakeClock())
    assert router.labels() == f"planner: local (ollama), decisions: local (heuristics), {label}"


def test_private_label_and_destinations(tmp_path: Path) -> None:
    router = load_router(write(tmp_path, LOCAL_PLANNER + OPENAI_STT), clock=FakeClock())
    assert router.labels(private=True).endswith("speech: off (Private mode)")  # security LOW 4
    assert router.model_destinations() == ()
    assert router.speech_destination(private=False) == "api.openai.com"
    assert router.speech_destination(private=True) is None
    assert router.destinations() == ("api.openai.com",)


def test_model_destinations_leave_out_the_speech_host(tmp_path: Path) -> None:
    text = PLANNER + job(
        "stt", "openai", model="w", base_url="https://stt.example.com/v1", allow_custom_host=True
    )
    router = load_router(write(tmp_path, text), clock=FakeClock())
    assert router.model_destinations() == ("api.anthropic.com",)
    assert router.destinations() == ("api.anthropic.com", "stt.example.com")
    assert router.speech_destination(private=False) == "stt.example.com"


def test_local_whisper_is_no_destination(tmp_path: Path) -> None:
    router = load_router(write(tmp_path, LOCAL_PLANNER + WHISPER_STT), clock=FakeClock())
    assert router.destinations() == () and router.speech_destination(private=False) is None


def test_router_issues_a_sealed_speech_route_with_a_pool_client(tmp_path: Path) -> None:
    pool = ClientPool(clock=FakeClock())
    seen: list[str] = []

    def factory(job_name: str, route: object) -> httpx.AsyncClient | None:
        seen.append(job_name)
        return pool.client_factory(job_name, route)  # type: ignore[arg-type]

    router = load_router(
        write(tmp_path, LOCAL_PLANNER + OPENAI_STT), clock=FakeClock(), client_factory=factory
    )
    stt = router.stt()
    assert isinstance(stt, SpeechRoute) and isinstance(stt.provider, OpenAISttProvider)
    assert stt.route is router.config.route("stt")
    assert seen == ["planner", "stt"] and len(pool.clients()) == 2
    assert stt.provider._client is pool.clients()[1]
    assert repr(stt) == "SpeechRoute(provider='openai', model='whisper-1')"
    with pytest.raises(AttributeError):
        stt.route = stt.route  # type: ignore[misc]


def test_speech_route_can_only_come_from_the_router(tmp_path: Path) -> None:
    router = load_router(write(tmp_path, LOCAL_PLANNER + OPENAI_STT), clock=FakeClock())
    stt = router.stt()
    assert isinstance(stt, SpeechRoute)
    with pytest.raises(TypeError):
        SpeechRoute(stt.route, stt.provider)
    with pytest.raises(TypeError):
        SpeechRoute(stt.route, stt.provider, _issued=object())


def test_on_device_is_the_marker(tmp_path: Path) -> None:
    router = load_router(write(tmp_path, LOCAL_PLANNER), clock=FakeClock())
    assert isinstance(router.stt(), OnDeviceSTT) and isinstance(router.provider_for("stt"), OnDeviceSTT)


def test_an_unsafe_stt_client_is_refused(tmp_path: Path) -> None:
    unsafe = ClientPool.register_for_tests(httpx.AsyncClient(follow_redirects=True, trust_env=False))
    with pytest.raises(ValueError):
        Router(load(tmp_path, LOCAL_PLANNER + OPENAI_STT), clock=FakeClock(),
               client_factory=lambda job_name, _r: unsafe if job_name == "stt" else None)  # fmt: skip


def test_errors_echo_no_values(tmp_path: Path) -> None:
    err = refused(
        tmp_path, PLANNER + job("stt", "openai", model="w", base_url="https://secret-host.example/v1")
    )
    assert_no_values(err, "secret-host")


# --- security review (F095) ---


def test_provider_for_stt_never_hands_out_the_adapter(tmp_path: Path) -> None:
    """MEDIUM: the sealed pair from `stt()` is the only way to the adapter, so nothing can skip the checks."""
    router = load_router(write(tmp_path, LOCAL_PLANNER + OPENAI_STT), clock=FakeClock())
    with pytest.raises(ValueError, match=r"Router.stt\(\)"):
        router.provider_for("stt")


def test_whisper_private_label_stays_local(tmp_path: Path) -> None:
    router = load_router(write(tmp_path, LOCAL_PLANNER + WHISPER_STT), clock=FakeClock())
    assert router.labels(private=True).endswith("speech: local (whisper_cpp)")


@pytest.mark.parametrize(("value", "ok"), [(120, True), (120.5, False), (121, False), (600, False)])
def test_stt_total_s_is_capped_at_120(tmp_path: Path, value: float, ok: bool) -> None:
    """LOW 5: a planted file can't hold a speech request open for longer than two minutes."""
    text = PLANNER + job("stt", "openai", model="whisper-1", total_s=value)
    if ok:
        assert stt_of(tmp_path, text).total_s == value
    else:
        refused(tmp_path, text, r"\[stt\] total_s: must be at most 120")
