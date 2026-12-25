"""ADR 0088: `[stt] provider = "deepgram"` (Flux streaming) in routing.toml."""

from pathlib import Path

import pytest

from hc.core.clock import FakeClock
from hc.providers.routing import OnDeviceSTT, Router
from unit.providers.routing_helpers import load
from unit.providers.test_routing_config import PLANNER, refused

CLOUD = '[stt]\nprovider = "deepgram"\nmode = "cloud"\n'
OFF = '[stt]\nprovider = "deepgram"\n'


def test_cloud_defaults(tmp_path: Path) -> None:
    route = load(tmp_path, PLANNER + CLOUD).route("stt")
    assert route is not None and route.provider_name == "deepgram" and route.streams
    assert route.stt_mode == "cloud" and route.model == "flux-general-en-v1.5"
    config = route.stream_config
    assert config is not None and config.key_env == "HC_DEEPGRAM_KEY"
    assert route.leaves_mac and route.host == "api.deepgram.com" and not route.custom_host
    assert "HC_DEEPGRAM" not in repr(route)


def test_on_device_mode_keeps_speech_here(tmp_path: Path) -> None:
    for text in (OFF, OFF + 'mode = "on_device"\n'):
        route = load(tmp_path, PLANNER + text).route("stt")
        assert route is not None and not route.streams and route.stt_mode == "on_device"
        assert not route.leaves_mac and route.host is None
        router = Router(load(tmp_path, PLANNER + text), clock=FakeClock())
        assert isinstance(router.stt(), OnDeviceSTT)
        assert "api.deepgram.com" not in router.destinations()


def test_cloud_is_a_destination(tmp_path: Path) -> None:
    router = Router(load(tmp_path, PLANNER + CLOUD), clock=FakeClock())
    assert "api.deepgram.com" in router.destinations()
    assert router.speech_destination(private=False) == "api.deepgram.com"
    assert router.speech_destination(private=True) is None
    assert "speech: cloud (deepgram)" in router.labels()
    assert "speech: off (Private mode)" in router.labels(private=True)


def test_tuning(tmp_path: Path) -> None:
    text = CLOUD + 'model = "flux-general-multi-v1.5"\neot_threshold = 0.8\neager_eot_threshold = 0.5\n'
    text += 'eot_timeout_ms = 3000\nkey_env = "HC_DEEPGRAM_WORK"\n'
    route = load(tmp_path, PLANNER + text).route("stt")
    assert route is not None and route.stream_config is not None
    config = route.stream_config
    assert (config.model, config.eot_threshold, config.eager_eot_threshold, config.eot_timeout_ms) == (
        "flux-general-multi-v1.5", 0.8, 0.5, 3000)  # fmt: skip
    assert config.key_env == "HC_DEEPGRAM_WORK"


@pytest.mark.parametrize(("extra", "match"), [
    ('mode = "always"\n', r"\[stt\] mode"),
    ('base_url = "https://evil.example/v2/listen"\n', r"unknown setting"),
    ('language = "en"\n', r"unknown setting"),
    ('model = "nova-3"\n', r"rejected by the deepgram adapter"),
    ('eot_threshold = 0.1\n', r"rejected by the deepgram adapter"),
    ('key_env = "HC_OPENAI_KEY"\n', r"key_env"),
])  # fmt: skip
def test_refusals(tmp_path: Path, extra: str, match: str) -> None:
    refused(tmp_path, PLANNER + OFF + extra, match, "evil.example", "nova-3", "HC_OPENAI_KEY")
