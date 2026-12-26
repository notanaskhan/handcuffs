"""F088: strict validation of the routing file at load (contract + rev 2 items 1, 2, 4, "Also"). Every
problem is a RoutingError at load, with a fixed message that never echoes a value from the file."""

from pathlib import Path

import pytest

from hc.providers.anthropic import AnthropicConfig
from hc.providers.gemini import GeminiConfig
from hc.providers.openai_compat import OpenAICompatConfig
from hc.providers.routing import OnDeviceSTT, RoutingError
from hc.providers.routing_config import CONFIG_CLASSES, DEFAULT_URLS
from hc.telemetry.timing import PROVIDERS
from unit.providers.routing_helpers import FAKE_KEY, assert_no_values, load

MODEL_JOBS = ["planner", "decisions"]
COMPAT = ["openai", "openrouter", "ollama", "lmstudio", "vllm"]
LOCAL_PROVIDERS = ["ollama", "lmstudio", "vllm"]
CLOUD_PROVIDERS = ["anthropic", "gemini", "openai", "openrouter"]
PLANNER = '[planner]\nprovider = "anthropic"\nmodel = "fake-claude-model"\n'


def job(name: str, provider: str, model: str | None = "fake-chat-model", **extra: object) -> str:
    lines = [f"[{name}]", f'provider = "{provider}"']
    if model is not None:
        lines.append(f'model = "{model}"')
    for key, value in extra.items():
        rendered = ("true" if value else "false") if isinstance(value, bool) else (
            f'"{value}"' if isinstance(value, str) else str(value))  # fmt: skip
        lines.append(f"{key} = {rendered}")
    return "\n".join(lines) + "\n"


def refused(tmp: Path, text: str, match: str | None = None, *values: str) -> RoutingError:
    with pytest.raises(RoutingError, match=match) as info:
        load(tmp, text)
    assert_no_values(info.value, *values)
    return info.value


# --- rev 2 item 1: job x provider table ---


@pytest.mark.parametrize("name", MODEL_JOBS)
@pytest.mark.parametrize(("provider", "kind"), [("anthropic", AnthropicConfig), ("gemini", GeminiConfig)]
                         + [(p, OpenAICompatConfig) for p in COMPAT])  # fmt: skip
def test_model_job_provider_table(tmp_path: Path, name: str, provider: str, kind: type) -> None:
    text = (PLANNER if name == "decisions" else "") + job(name, provider)
    route = load(tmp_path, text).route(name)
    assert route is not None and route.provider_name == provider
    assert type(route.adapter_config) is kind
    if kind is OpenAICompatConfig:
        assert isinstance(route.adapter_config, OpenAICompatConfig)
        assert route.adapter_config.name == provider


def test_default_urls_and_key_envs(tmp_path: Path) -> None:
    expected = {
        "anthropic": "https://api.anthropic.com", "gemini": "https://generativelanguage.googleapis.com",
        "openai": "https://api.openai.com/v1", "openrouter": "https://openrouter.ai/api/v1",
        "ollama": "http://localhost:11434/v1", "lmstudio": "http://localhost:1234/v1",
        "vllm": "http://localhost:8000/v1",
    }  # fmt: skip
    for provider, url in expected.items():
        route = load(tmp_path, job("planner", provider)).route("planner")
        assert route is not None and route.adapter_config is not None
        assert route.adapter_config.base_url == url
        assert route.adapter_config.key_env == f"HC_{provider.upper()}_KEY"


@pytest.mark.parametrize("provider", sorted(PROVIDERS - {"on_device", "openai", "whisper_cpp"}))
def test_stt_only_on_device(tmp_path: Path, provider: str) -> None:
    """F095 rev 2 item 7: every non-STT provider stays refused, with or without a model."""
    for model in (None, "m"):
        refused(tmp_path, PLANNER + job("stt", provider, model=model),
                r"\[stt\] provider: must be on_device, openai, whisper_cpp or deepgram")  # fmt: skip


@pytest.mark.parametrize("provider", ["openai", "whisper_cpp"])
def test_stt_http_provider_without_model(tmp_path: Path, provider: str) -> None:
    refused(tmp_path, PLANNER + job("stt", provider, model=None), r"\[stt\] model: required")


def test_stt_on_device_and_default(tmp_path: Path) -> None:
    explicit = load(tmp_path, PLANNER + '[stt]\nprovider = "on_device"\n').route("stt")
    default = load(tmp_path, PLANNER).route("stt")
    for route in (explicit, default):
        assert route is not None and route.provider_name == "on_device"
        assert route.adapter_config is None and route.model is None


@pytest.mark.parametrize("name", MODEL_JOBS)
@pytest.mark.parametrize("provider", ["fake", "on_device", "whisper_cpp", "apple", "nope", "Anthropic"])
def test_other_pairings_refused(tmp_path: Path, name: str, provider: str) -> None:
    text = (PLANNER if name == "decisions" else "") + job(name, provider)
    refused(tmp_path, text, rf"\[{name}\] provider: must be one of anthropic, gemini, ")


def test_stt_extra_settings_refused(tmp_path: Path) -> None:
    refused(tmp_path, PLANNER + '[stt]\nprovider = "on_device"\nmodel = "x"\n', r"\[stt\] has an unknown")


# --- rev 2 item 2: jobs ---


def test_planner_required(tmp_path: Path) -> None:
    refused(tmp_path, job("decisions", "ollama"), r"needs a \[planner\] job")
    refused(tmp_path, "", r"needs a \[planner\] job")


def test_decisions_optional(tmp_path: Path) -> None:
    assert load(tmp_path, PLANNER).route("decisions") is None


def test_unknown_job_refused_without_its_name(tmp_path: Path) -> None:
    secret_job = "sk-test-FAKE0000jobname"
    text = PLANNER + f'["{secret_job}"]\nprovider = "anthropic"\n'
    refused(tmp_path, text, "unknown job", secret_job, "sk-")


def test_job_must_be_a_table(tmp_path: Path) -> None:
    refused(tmp_path, 'planner = "anthropic"\n', r"\[planner\] must be a table")


# --- rev 2 item 4: no values in errors; unknown keys ---


def test_unknown_setting_refused_without_its_name(tmp_path: Path) -> None:
    refused(tmp_path, PLANNER + f'"{FAKE_KEY}" = 1\n', r"\[planner\] has an unknown setting", FAKE_KEY)


@pytest.mark.parametrize(("field", "text"), [
    ("key_env", PLANNER + f'key_env = "{FAKE_KEY}"\n'),
    ("model", job("planner", "anthropic", model=FAKE_KEY)),
    ("base_url", PLANNER + f'base_url = "http://{FAKE_KEY}.example.test/v1"\n'),
    ("base_url", PLANNER + f'base_url = "https://{FAKE_KEY}.example.test/v1"\n'),
    ("provider", job("planner", FAKE_KEY)),
])  # fmt: skip
def test_key_shaped_values_never_echoed(tmp_path: Path, field: str, text: str) -> None:
    err = refused(tmp_path, text, rf"\[planner\] {field}:", FAKE_KEY, "sk-", "FAKE0000")
    assert "example.test" not in str(err)


def test_missing_model_refused(tmp_path: Path) -> None:
    refused(tmp_path, job("planner", "anthropic", model=None), r"\[planner\] model: required")


@pytest.mark.parametrize("model", ["http://evil.test/model", "has space", "x" * 101, ""])
def test_bad_model_refused(tmp_path: Path, model: str) -> None:
    refused(tmp_path, job("planner", "openai", model=model), r"\[planner\] model:", model or "\x00")


def test_gemini_model_must_be_a_path_segment(tmp_path: Path) -> None:
    refused(tmp_path, job("planner", "gemini", model="models/gemini-2.5-flash"), r"\[planner\] model:")


WRONG_TYPES = [("provider", 3), ("model", 1.5), ("base_url", "[1]"), ("key_env", "true"),
               ("allow_custom_host", '"yes"')]  # fmt: skip


@pytest.mark.parametrize(("field", "value"), WRONG_TYPES)
def test_wrong_types_refused(tmp_path: Path, field: str, value: str | int | float) -> None:
    base = {"provider": '"anthropic"', "model": '"fake-claude-model"', field: str(value)}
    text = "[planner]\n" + "".join(f"{k} = {v}\n" for k, v in base.items())
    refused(tmp_path, text, rf"\[planner\] {field}:")


@pytest.mark.parametrize("extra", ["connect_s = -1", "read_s = true", "total_s = 1e999",
                                   'anthropic_version = "latest"', "max_tokens_cap = 0",
                                   "send_key_locally = 1", "connect_s = " + "9" * 400])  # fmt: skip
def test_adapter_config_validates_settings(tmp_path: Path, extra: str) -> None:
    refused(tmp_path, PLANNER + extra + "\n", r"\[planner\] settings rejected by the anthropic adapter")


def test_adapter_options_accepted(tmp_path: Path) -> None:
    text = PLANNER + "connect_s = 2\nread_s = 10.5\nmax_tokens_cap = 1024\n" + job(
        "decisions", "openai", token_field="max_tokens", send_key_locally=False)  # fmt: skip
    config = load(tmp_path, text)
    planner, decisions = config.route("planner"), config.route("decisions")
    assert planner is not None and isinstance(planner.adapter_config, AnthropicConfig)
    assert planner.adapter_config.connect_s == 2 and planner.adapter_config.max_tokens_cap == 1024
    assert decisions is not None and isinstance(decisions.adapter_config, OpenAICompatConfig)
    assert decisions.adapter_config.token_field == "max_tokens"


@pytest.mark.parametrize(("provider", "extra"), [("openai", "max_tokens_cap = 5"),
                                                 ("anthropic", 'token_field = "max_tokens"'),
                                                 ("gemini", 'anthropic_version = "2023-06-01"'),
                                                 ("openai", 'name = "anthropic"')])  # fmt: skip
def test_options_of_another_adapter_refused(tmp_path: Path, provider: str, extra: str) -> None:
    refused(tmp_path, job("planner", provider) + extra + "\n", r"\[planner\] has an unknown setting")


def test_gemini_versioned_base_refused(tmp_path: Path) -> None:
    text = job("planner", "gemini", base_url="https://generativelanguage.googleapis.com/v1beta")
    refused(tmp_path, text, r"\[planner\] settings rejected by the gemini adapter")


# --- contract: key env names ---


@pytest.mark.parametrize(("provider", "key_env"), [
    ("openai", "OPENAI_API_KEY"), ("openai", "HC_ANTHROPIC_KEY"), ("anthropic", "HC_OPENAI_KEY"),
    ("openai", "HC_OPENAIX"), ("openai", "HC_OPENAI_"), ("openai", "HC_openai_KEY"),
    ("gemini", "HC_GEMINI_" + "X" * 60), ("ollama", "HC_OPENROUTER_KEY"),
])  # fmt: skip
def test_key_env_must_belong_to_the_provider(tmp_path: Path, provider: str, key_env: str) -> None:
    echoed = () if key_env == f"HC_{provider.upper()}_" else (key_env,)  # the prefix is in the hint
    refused(tmp_path, job("planner", provider, key_env=key_env), r"\[planner\] key_env:", *echoed)


def test_key_env_variants_accepted(tmp_path: Path) -> None:
    route = load(tmp_path, job("planner", "openrouter", key_env="HC_OPENROUTER_WORK_2")).route("planner")
    assert route is not None and route.adapter_config is not None
    assert route.adapter_config.key_env == "HC_OPENROUTER_WORK_2"


# --- contract: URLs and custom hosts ---


@pytest.mark.parametrize("url", ["http://api.example.test/v1", "ftp://localhost/v1", "https://u:p@h.test",
                                 "https://h.test/v1?x=1", "https://h.test/v1#f", "not a url"])  # fmt: skip
def test_bad_base_url_refused(tmp_path: Path, url: str) -> None:
    text = job("planner", "openai", base_url=url, allow_custom_host=True)
    refused(tmp_path, text, r"\[planner\] base_url:", url)


@pytest.mark.parametrize("provider", CLOUD_PROVIDERS)
@pytest.mark.parametrize("url", ["https://proxy.example.test/v1", "https://api.anthropic.com.evil.test",
                                 "https://localhost/v1", "http://127.0.0.1:9/v1"])  # fmt: skip
def test_cloud_provider_custom_host_needs_flag(tmp_path: Path, provider: str, url: str) -> None:
    refused(tmp_path, job("planner", provider, base_url=url), r"allow_custom_host = true", url)
    route = load(tmp_path, job("planner", provider, base_url=url, allow_custom_host=True)).route("planner")
    assert route is not None and route.adapter_config is not None and route.adapter_config.base_url == url


def test_default_host_with_other_port_needs_flag(tmp_path: Path) -> None:
    refused(tmp_path, job("planner", "anthropic", base_url="https://api.anthropic.com:8443"), "allow_custom")


@pytest.mark.parametrize("provider", LOCAL_PROVIDERS)
@pytest.mark.parametrize("url", ["http://localhost:9999/v1", "http://127.0.0.1:1/v1", "http://[::1]:2/v1",
                                 "https://localhost/v1"])  # fmt: skip
def test_local_provider_local_hosts_need_no_flag(tmp_path: Path, provider: str, url: str) -> None:
    route = load(tmp_path, job("planner", provider, base_url=url)).route("planner")
    assert route is not None and route.local


@pytest.mark.parametrize("provider", LOCAL_PROVIDERS)
@pytest.mark.parametrize("url", ["https://gpu.example.test/v1", "https://localhost.evil.com/v1"])
def test_local_provider_remote_host_needs_flag(tmp_path: Path, provider: str, url: str) -> None:
    refused(tmp_path, job("planner", provider, base_url=url), r"allow_custom_host = true", url)
    route = load(tmp_path, job("planner", provider, base_url=url, allow_custom_host=True)).route("planner")
    assert route is not None and not route.local


def test_allow_custom_host_false_is_the_default(tmp_path: Path) -> None:
    text = job("planner", "openai", base_url="https://proxy.example.test/v1", allow_custom_host=False)
    refused(tmp_path, text, "allow_custom_host = true")


def test_stt_route_is_marker() -> None:
    assert OnDeviceSTT().name == "on_device"


def test_routable_providers_are_telemetry_providers() -> None:
    assert set(CONFIG_CLASSES) <= PROVIDERS and set(DEFAULT_URLS) == set(CONFIG_CLASSES)


# --- security review: send_key_locally, custom hosts, repr ---


@pytest.mark.parametrize("provider", LOCAL_PROVIDERS)
def test_send_key_locally_allowed_for_local_provider_on_local_host(tmp_path: Path, provider: str) -> None:
    route = load(tmp_path, job("planner", provider, send_key_locally=True)).route("planner")
    assert route is not None and isinstance(route.adapter_config, OpenAICompatConfig)
    assert route.adapter_config.send_key_locally is True and not route.custom_host


@pytest.mark.parametrize(("provider", "url"), [
    ("anthropic", "http://127.0.0.1:8080"), ("openai", "http://localhost:9/v1"), ("gemini", "http://[::1]:7"),
    ("openrouter", "https://localhost/v1"), ("ollama", "https://gpu.example.test/v1"),
    ("vllm", "https://localhost.evil.com/v1"),
])  # fmt: skip
def test_send_key_locally_refused_elsewhere(tmp_path: Path, provider: str, url: str) -> None:
    text = job("planner", provider, base_url=url, allow_custom_host=True, send_key_locally=True)
    refused(
        tmp_path, text, r"\[planner\] send_key_locally: only for ollama, lmstudio or vllm on a local host"
    )


@pytest.mark.parametrize("provider", CLOUD_PROVIDERS)
def test_send_key_locally_refused_for_cloud_provider_default(tmp_path: Path, provider: str) -> None:
    refused(tmp_path, job("planner", provider, send_key_locally=True), r"send_key_locally: only for")


@pytest.mark.parametrize(("provider", "url", "custom"), [
    ("anthropic", "https://api.anthropic.com", False), ("anthropic", "http://127.0.0.1:8080", True),
    ("openai", "https://localhost/v1", True), ("ollama", "http://127.0.0.1:5/v1", False),
    ("ollama", "https://gpu.example.test/v1", True),
])  # fmt: skip
def test_custom_host_flag_on_route(tmp_path: Path, provider: str, url: str, custom: bool) -> None:
    route = load(tmp_path, job("planner", provider, base_url=url, allow_custom_host=True)).route("planner")
    assert route is not None and route.custom_host is custom


def test_idn_host_is_ascii(tmp_path: Path) -> None:
    lookalike = "https://" + chr(0x430) + "pi.anthropic.com"  # Cyrillic a
    text = job("planner", "anthropic", base_url=lookalike, allow_custom_host=True)
    route = load(tmp_path, text).route("planner")
    assert route is not None and route.host == "xn--pi-6kc.anthropic.com" and route.custom_host


def test_repr_holds_no_url_or_key_env(tmp_path: Path) -> None:
    text = job("planner", "openai", base_url="https://proxy.example.test/v1", allow_custom_host=True,
               key_env="HC_OPENAI_WORK")  # fmt: skip
    config = load(tmp_path, text)
    route = config.route("planner")
    for shown in (repr(config), repr(route), str(config), str(route)):
        for forbidden in ("HC_", "://", "proxy.example.test", "/v1"):
            assert forbidden not in shown, forbidden
    assert "openai" in repr(route)


# --- engine R3 item 4: an anthropic planner runs the engine unless the file says "ax" ---


def test_anthropic_planner_acts_by_vision_by_default(tmp_path: Path) -> None:
    route = load(tmp_path, PLANNER).route("planner")
    assert route is not None and route.acting == "vision"


def test_acting_ax_still_opts_out(tmp_path: Path) -> None:
    route = load(tmp_path, PLANNER + 'acting = "ax"\n').route("planner")
    assert route is not None and route.acting == "ax"


@pytest.mark.parametrize("provider", ["gemini", *COMPAT])
def test_other_planners_keep_ax(tmp_path: Path, provider: str) -> None:
    route = load(tmp_path, job("planner", provider)).route("planner")
    assert route is not None and route.acting == "ax"


def test_anthropic_decisions_job_is_not_acting(tmp_path: Path) -> None:
    route = load(tmp_path, PLANNER + job("decisions", "anthropic")).route("decisions")
    assert route is not None and route.acting == "ax"
