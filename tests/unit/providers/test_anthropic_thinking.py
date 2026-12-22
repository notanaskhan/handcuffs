"""speed (ADR 0069): the planner route runs with thinking off and effort low by default, the fixed system
prompt is a cache breakpoint, and routing.toml can turn thinking back on. Offline: fakes and parsed dicts."""

import json
from typing import Any

import pytest

from hc.providers.anthropic import AnthropicConfig, request_body
from hc.providers.anthropic_thinking import check_combination, planner_defaults, thinking_field
from hc.providers.routing import RoutingError
from hc.providers.routing_config import parse_routing
from unit.providers.compat_helpers import request

SONNET = "claude-sonnet-5-5"


@pytest.mark.parametrize(
    ("model", "off", "on"),
    [
        (SONNET, {"type": "between_tools"}, None),  # disabled is a 400 on Sonnet 5.5
        ("claude-opus-5-5", None, None),  # thinking can't be disabled: effort is the lever
        ("claude-fable-5-1", None, None),
        ("claude-opus-5", {"type": "disabled"}, None),
        ("claude-sonnet-5", {"type": "disabled"}, None),
        ("claude-opus-4-8", {"type": "disabled"}, {"type": "adaptive"}),
        ("claude-opus-4-6", None, {"type": "adaptive"}),
        ("claude-sonnet-4-6", None, {"type": "adaptive"}),
        ("claude-haiku-4-5", None, None),
        ("claude-haiku-4-5-20251001", None, None),
        ("fake-chat-model", None, None),  # unknown: the request stays as before
        ("claude-sonnet-5-6", None, None),  # a future model is never guessed at
    ],
)
def test_thinking_field_per_model(model: str, off: Any, on: Any) -> None:
    assert thinking_field(model, "off") == off
    assert thinking_field(model, "on") == on
    assert thinking_field(model, None) is None


def test_planner_defaults_fill_only_what_is_unset() -> None:
    assert planner_defaults(SONNET, {}) == {"thinking": "off", "effort": "low"}
    assert planner_defaults(SONNET, {"thinking": "on"}) == {"thinking": "on", "effort": "low"}
    assert planner_defaults(SONNET, {"effort": "high"}) == {"thinking": "off", "effort": "high"}
    assert planner_defaults("claude-haiku-4-5", {}) == {"thinking": "off"}  # Haiku 4.5 rejects effort
    assert planner_defaults("fake-chat-model", {}) == {"thinking": "off"}


@pytest.mark.parametrize(
    ("model", "thinking", "effort", "bad"),
    [
        (SONNET, "off", "xhigh", True),  # between_tools is high or below only
        (SONNET, "off", "max", True),
        (SONNET, "off", "high", False),
        (SONNET, "on", "max", False),
        ("claude-opus-5", "off", "max", True),
        ("claude-opus-5-5", "off", "max", False),  # nothing is sent for off: no conflict
        ("claude-haiku-4-5", None, "low", True),
        ("fake-chat-model", "off", "max", False),
        (SONNET, ["off"], ["max"], False),  # wrong types are AnthropicConfig's to reject
    ],
)
def test_combinations_the_api_rejects(model: str, thinking: Any, effort: Any, bad: bool) -> None:
    assert (check_combination(model, thinking, effort) is not None) is bad


def _body(**kw: Any) -> dict[str, Any]:
    req = request(model=SONNET)
    return json.loads(request_body(req, 8192, **kw))  # type: ignore[no-any-return]


def test_body_for_the_fast_planner() -> None:
    body = _body(effort="low", thinking="off", cache_system=True)
    assert body["thinking"] == {"type": "between_tools"}
    assert body["output_config"] == {"effort": "low"}
    assert body["system"] == [
        {"type": "text", "text": "You are a fake planner.", "cache_control": {"type": "ephemeral"}}
    ]
    assert isinstance(body["messages"][0]["content"], str)  # the screen and task stay after the breakpoint


def test_body_defaults_are_unchanged_without_settings() -> None:
    body = _body()
    assert "thinking" not in body and "output_config" not in body
    assert body["system"] == "You are a fake planner."


def test_empty_system_is_never_a_cached_block() -> None:
    body = json.loads(request_body(request(system=""), 8192, cache_system=True))
    assert body["system"] == ""


@pytest.mark.parametrize("value", ["", "OFF", "adaptive", "disabled", 1, True])
def test_bad_thinking_rejected_at_config(value: object) -> None:
    with pytest.raises((ValueError, TypeError), match="thinking"):
        AnthropicConfig(base_url="https://api.anthropic.com", key_env="HC_ANTHROPIC_KEY", thinking=value)  # type: ignore[arg-type]


def test_bad_cache_system_rejected_at_config() -> None:
    with pytest.raises(TypeError, match="cache_system"):
        AnthropicConfig(base_url="https://api.anthropic.com", key_env="HC_ANTHROPIC_KEY", cache_system=1)  # type: ignore[arg-type]


def _planner(**table: Any) -> AnthropicConfig:
    data = {"planner": {"provider": "anthropic", "model": SONNET, **table}}
    config = parse_routing(data).route("planner")
    assert config is not None and isinstance(config.adapter_config, AnthropicConfig)
    return config.adapter_config


def test_routing_planner_defaults_to_fast() -> None:
    config = _planner()
    assert (config.thinking, config.effort, config.cache_system) == ("off", "low", True)


def test_routing_opt_in_turns_thinking_back_on() -> None:
    config = _planner(thinking="on", effort="high")
    assert (config.thinking, config.effort) == ("on", "high")


def test_routing_decisions_keep_the_model_defaults() -> None:
    data = {"planner": {"provider": "anthropic", "model": SONNET},
            "decisions": {"provider": "anthropic", "model": SONNET}}  # fmt: skip
    route = parse_routing(data).route("decisions")
    assert route is not None and isinstance(route.adapter_config, AnthropicConfig)
    assert (route.adapter_config.thinking, route.adapter_config.effort) == (None, None)


def test_routing_rejects_off_with_xhigh_at_start_up() -> None:
    with pytest.raises(RoutingError, match=r"\[planner\] thinking"):
        _planner(effort="xhigh")


def test_routing_rejects_a_bad_thinking_value() -> None:
    with pytest.raises(RoutingError, match="rejected by the anthropic adapter"):
        _planner(thinking="adaptive")
