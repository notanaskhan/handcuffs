"""Strict validation of the parsed routing file into a `RoutingConfig` (F088, docs/sprints/F088.md rev 2).

File shape (one table per job; only `planner` is required):

    [planner]
    provider = "anthropic"          # anthropic | gemini | openai | openrouter | ollama | lmstudio | vllm
    model = "claude-model-id"
    # base_url = "..."              # default: the provider's usual endpoint
    # key_env = "HC_ANTHROPIC_KEY"  # default HC_<PROVIDER>_KEY; must start with HC_<PROVIDER>_
    # allow_custom_host = true      # needed for any host other than the provider's usual one
    # connect_s, read_s, total_s, send_key_locally, and the adapter's own options
    # vision = true | false         # F089: overrides the provider's declared image support
    # effort = "low"                # anthropic only: output_config.effort (how much the model thinks)
    # thinking = "off"              # anthropic only: "off" | "on" (speed, ADR 0069). The planner defaults
                                    # to thinking off and effort low where the model takes them; "on" plus
                                    # effort = "high" is the old behaviour
    # cache_system = true           # anthropic only: cache the fixed system prompt (default true)
    # acting = "ax"                 # planner only (ADR 0073/0075). An anthropic planner runs the engine
                                    # (live map + computer-use loop) by default (engine R3 item 4); "ax"
                                    # keeps the old line grammar; other providers have only "ax"
    # cu_model = "claude-sonnet-5-6"  # planner only: the computer-use model (default claude-sonnet-5-6)

    [roles]                         # optional (ADR 0086, hc.providers.roles): fast / planner / recovery
                                    # models and escalate_after; absent: the defaults
    [decisions]                     # optional: absent means heuristics only
    [stt]                           # optional: on_device (default, the client's Apple speech) | openai |
                                    # whisper_cpp; an HTTP route takes model, base_url, key_env,
                                    # allow_custom_host, language, path, connect_s, read_s, total_s,
                                    # send_key_locally (F095). ADR 0088: deepgram (Flux streaming)
                                    # takes mode = "on_device" (default) | "cloud", model, key_env
                                    # (HC_DEEPGRAM_*), eot_threshold, eager_eot_threshold, eot_timeout_ms;
                                    # no base_url (the host is fixed)

Every adapter config is built here, by the adapter's own config class, so a bad value fails at start-up
and never mid-task. Rules that limit where a planted file can send a key: the key env must be named for
the provider (`HC_OPENAI_*` can't point at the Anthropic key), and a host other than the provider's usual
one (a local host for ollama, lmstudio and vllm) needs `allow_custom_host = true` in that job's table and
is marked `custom_host` (labelled "custom host", and listed by `Router.destinations()` even when local).
`send_key_locally = true` is allowed only for ollama, lmstudio or vllm on a local host, so a cloud key is
never sent to a local stand-in for a cloud provider.

F095 `[stt]`: openai's usual host is https `api.openai.com`; whisper_cpp's is any local host (default
`http://127.0.0.1:8080`, path `inference`). That rule is for `[stt]` only: LOCAL_PROVIDERS is unchanged.
`send_key_locally` is allowed only for whisper_cpp on a local host. whisper.cpp has no auth of its own, so a
remote whisper.cpp server (https, behind the user's proxy, `allow_custom_host = true`) needs its key in
HC_WHISPER_CPP_KEY (or the configured HC_WHISPER_CPP_* name), sent as a Bearer token.

"Local" is exactly `http_common.check_base_url`'s flag (host is localhost, 127.0.0.1 or ::1). A local
proxy may still forward prompts to the cloud; routing can't see past it.

Errors are fixed messages naming only a known job and field; unknown jobs, settings and values are never
echoed. Each is raised outside any `except` block, so nothing chains back to a library error.
"""

import dataclasses
import functools
import re
import types
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from hc.providers import gemini
from hc.providers import http_common as http
from hc.providers.anthropic import AnthropicConfig
from hc.providers.anthropic_thinking import check_combination, planner_defaults
from hc.providers.gemini import GeminiConfig
from hc.providers.openai_compat import OpenAICompatConfig
from hc.providers.roles import ModelRoles, parse_roles
from hc.providers.routing_file import RoutingError
from hc.providers.stt import STT_DEFAULT_URLS, STT_LOCAL_PROVIDERS, STT_PATHS, stt_usual_host
from hc.providers.stt_flux import DEFAULT_MODEL as FLUX_MODEL
from hc.providers.stt_flux import FluxConfig
from hc.providers.stt_openai import MAX_TOTAL_S, SttConfig, language_ok
from hc.telemetry.timing import check_model

__all__ = ["JOBS", "AdapterConfig", "JobRoute", "OnDeviceSTT", "RoutingConfig", "SttConfig", "parse_routing"]

type AdapterConfig = AnthropicConfig | GeminiConfig | OpenAICompatConfig

JOBS = ("planner", "decisions", "stt")
MODEL_JOBS = ("planner", "decisions")
ON_DEVICE = "on_device"
CONFIG_CLASSES: dict[str, type[AdapterConfig]] = {
    "anthropic": AnthropicConfig, "gemini": GeminiConfig, "openai": OpenAICompatConfig,
    "openrouter": OpenAICompatConfig, "ollama": OpenAICompatConfig, "lmstudio": OpenAICompatConfig,
    "vllm": OpenAICompatConfig,
}  # fmt: skip
DEFAULT_URLS = {
    "anthropic": "https://api.anthropic.com", "gemini": "https://generativelanguage.googleapis.com",
    "openai": "https://api.openai.com/v1", "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1", "lmstudio": "http://localhost:1234/v1",
    "vllm": "http://localhost:8000/v1",
}  # fmt: skip
LOCAL_PROVIDERS = frozenset({"ollama", "lmstudio", "vllm"})
STT_CONFIG_CLASSES: dict[str, type[SttConfig]] = {"openai": SttConfig, "whisper_cpp": SttConfig}
STT_COMMON = frozenset({"provider", "model", "base_url", "key_env", "allow_custom_host"})
STT_OPTIONS = frozenset({"language", "path", "connect_s", "read_s", "total_s", "send_key_locally"})
COMMON = frozenset(
    {"provider", "model", "base_url", "key_env", "allow_custom_host", "vision", "acting", "cu_model", "sends"}
)  # vision-core: [planner] acting = "ax" | "vision", cu_model; human 2026-12-25: sends = "ask" | "never_ask"
_SET_BY_ROUTING = frozenset({"base_url", "key_env", "name"})

TABLES = (*JOBS, "roles")  # ADR 0086: [roles] is a table, not a job (no adapter of its own)
UNKNOWN_JOB = "routing config has an unknown job (known: planner, decisions, stt, roles)"
NO_PLANNER = "routing config needs a [planner] job"
MODEL_PROVIDERS = ", ".join(sorted(CONFIG_CLASSES))
BAD_URL = "must be https://, or http:// to a local host, with no credentials, query or fragment"
SEND_KEY_LOCALLY = "only for ollama, lmstudio or vllm on a local host"
CUSTOM_HOST = "not the provider's usual host; set allow_custom_host = true in this job to use it"
STT_PROVIDER = "[stt] provider: must be on_device, openai, whisper_cpp or deepgram"
STREAM_PROVIDER = "deepgram"  # ADR 0088: streaming [stt] (Deepgram Flux)
STREAM_SETTINGS = frozenset({"provider", "mode", "model", "key_env", "eot_threshold", "eager_eot_threshold",
                             "eot_timeout_ms"})  # fmt: skip
STT_MODES = ("on_device", "cloud")


@dataclass(frozen=True, slots=True)
class OnDeviceSTT:
    """Marker for the client's on-device Apple speech recognition; the brain has no adapter for it."""

    name: str = ON_DEVICE


@dataclass(frozen=True, slots=True)
class JobRoute:
    """One job's route. The repr leaves out the adapter config, so no URL or key env name is shown.
    A model job has `adapter_config`; an HTTP `[stt]` route has `stt_config` (F095); on-device has neither."""

    provider_name: str
    model: str | None  # None only for on-device speech
    adapter_config: AdapterConfig | None = dataclasses.field(
        default=None, repr=False
    )  # None only for on-device speech
    custom_host: bool = False  # not the provider's usual host (allow_custom_host = true)
    vision: bool | None = None  # F089: routing.toml's image-support override; None = not set
    stt_config: SttConfig | None = dataclasses.field(default=None, repr=False)  # F095: HTTP [stt] only
    # ADR 0088: a streaming [stt] route (deepgram) and its mode; on_device keeps speech on this Mac
    stream_config: FluxConfig | None = dataclasses.field(default=None, repr=False)
    stt_mode: str = "on_device"
    acting: str = "ax"  # vision-core (ADR 0073): [planner] only; "vision" = the computer-use loop (anthropic)
    cu_model: str | None = None  # vision-core: the computer-use model (default claude-sonnet-5-6)
    sends: str = "ask"  # human 2026-12-25: [planner] sends = "never_ask": every send runs without a card

    @property
    def connection(self) -> AdapterConfig | SttConfig | FluxConfig | None:
        """Whichever config holds the route's base URL; None for on-device speech (a streaming route in
        `on_device` mode included: nothing is sent while it is in that mode)."""
        if self.stream_config is not None:
            return self.stream_config if self.stt_mode == "cloud" else None
        return self.adapter_config if self.adapter_config is not None else self.stt_config

    @property
    def streams(self) -> bool:
        """ADR 0088: speech streams to a cloud provider (deepgram in `cloud` mode)."""
        return self.stream_config is not None and self.stt_mode == "cloud"

    @property
    def local(self) -> bool:
        config = self.connection
        if config is None:
            return True
        return http.check_base_url(config.base_url)[1]

    @property
    def leaves_mac(self) -> bool:
        """F095: what goes to this route may leave this Mac (a cloud host, or any custom host)."""
        return not self.local or self.custom_host

    @property
    def host(self) -> str | None:
        """The host in ASCII (punycode for an IDN host), never decoded Unicode."""
        config = self.connection
        if config is None:
            return None
        return http.check_base_url(config.base_url)[0].raw_host.decode("ascii")


@dataclass(frozen=True, slots=True)
class RoutingConfig:
    """Job -> route, read once. `planner` and `stt` are always present; `decisions` may be absent."""

    routes: Mapping[str, JobRoute]
    roles: ModelRoles = dataclasses.field(default_factory=ModelRoles)  # ADR 0086: role -> model

    def __post_init__(self) -> None:
        object.__setattr__(self, "routes", types.MappingProxyType(dict(self.routes)))

    def route(self, job: str) -> JobRoute | None:
        return self.routes.get(job)


def parse_routing(data: Mapping[str, Any]) -> RoutingConfig:
    if any(name not in TABLES for name in data):
        raise RoutingError(UNKNOWN_JOB)
    if "planner" not in data:
        raise RoutingError(NO_PLANNER)
    routes = {name: _model_route(name, data[name]) for name in MODEL_JOBS if name in data}
    routes["stt"] = _stt_route(data.get("stt", {"provider": ON_DEVICE}))
    return RoutingConfig(routes, parse_roles(data.get("roles"), routes["planner"].cu_model))


def _table(job: str, value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RoutingError(f"[{job}] must be a table")
    return value


def _string(job: str, table: Mapping[str, Any], field: str) -> str | None:
    value = table.get(field)
    if value is not None and type(value) is not str:
        raise RoutingError(f"[{job}] {field}: must be a string")
    return value


def _stt_route(value: object) -> JobRoute:
    table = _table("stt", value)
    provider = table.get("provider")
    if provider == ON_DEVICE:
        if set(table) - {"provider"}:
            raise RoutingError("[stt] has an unknown setting (only provider is allowed)")
        return JobRoute(ON_DEVICE, None, None)
    if provider == STREAM_PROVIDER:
        return _stream_route(table)
    if type(provider) is not str or provider not in STT_CONFIG_CLASSES:
        raise RoutingError(STT_PROVIDER)
    if set(table) - STT_COMMON - STT_OPTIONS:
        raise RoutingError("[stt] has an unknown setting")
    model = _model("stt", provider, _string("stt", table, "model"))
    usual = functools.partial(stt_usual_host, provider)
    base_url, custom = _base_url("stt", table, STT_DEFAULT_URLS[provider], usual)
    key_env = _key_env("stt", provider, _string("stt", table, "key_env"))
    settings = {k: v for k, v in table.items() if k in STT_OPTIONS}
    if settings.get("send_key_locally") is True and (provider not in STT_LOCAL_PROVIDERS or custom):
        raise RoutingError("[stt] send_key_locally: only for whisper_cpp on a local host")
    if "language" in settings and not language_ok(settings["language"]):
        raise RoutingError("[stt] language: must be a two-letter ISO-639-1 code")
    total = settings.get("total_s")
    if type(total) in (int, float) and total > MAX_TOTAL_S:  # type: ignore[operator]
        raise RoutingError("[stt] total_s: must be at most 120")
    if "path" in settings and settings["path"] not in STT_PATHS:
        raise RoutingError("[stt] path: must be audio/transcriptions or inference")
    config: SttConfig | None = None
    try:
        config = SttConfig(base_url=base_url, key_env=key_env, name=provider, **settings)
    except Exception:  # any rejection by the adapter's own checks; its message is never used
        config = None
    if config is None:
        raise RoutingError(f"[stt] settings rejected by the {provider} adapter")
    return JobRoute(provider, model, None, custom, None, config)


def _stream_route(table: Mapping[str, Any]) -> JobRoute:
    """ADR 0088: `[stt] provider = "deepgram"`: Flux streaming, used only in `mode = "cloud"`."""
    if set(table) - STREAM_SETTINGS:
        raise RoutingError("[stt] has an unknown setting")
    mode = table.get("mode", ON_DEVICE)
    if mode not in STT_MODES:
        raise RoutingError("[stt] mode: must be on_device or cloud")
    model = _model("stt", STREAM_PROVIDER, _string("stt", table, "model") or FLUX_MODEL)
    key_env = _key_env("stt", STREAM_PROVIDER, _string("stt", table, "key_env"))
    tuning = {k: table[k] for k in ("eot_threshold", "eager_eot_threshold", "eot_timeout_ms") if k in table}
    config: FluxConfig | None = None
    try:
        config = FluxConfig(key_env=key_env, model=model, **tuning)
    except Exception:  # any rejection by the adapter's own checks; its message is never used
        config = None
    if config is None:
        raise RoutingError("[stt] settings rejected by the deepgram adapter")
    return JobRoute(STREAM_PROVIDER, model, None, stream_config=config, stt_mode=mode)


def _model_route(job: str, value: object) -> JobRoute:
    table = _table(job, value)
    provider = _string(job, table, "provider")
    if provider not in CONFIG_CLASSES:
        raise RoutingError(f"[{job}] provider: must be one of {MODEL_PROVIDERS}")
    cls = CONFIG_CLASSES[provider]
    options = {f.name for f in dataclasses.fields(cls)} - _SET_BY_ROUTING
    if set(table) - COMMON - options:
        raise RoutingError(f"[{job}] has an unknown setting")
    model = _model(job, provider, _string(job, table, "model"))
    base_url, custom = _base_url(job, table, DEFAULT_URLS[provider], functools.partial(_usual_host, provider))
    key_env = _key_env(job, provider, _string(job, table, "key_env"))
    settings = {k: v for k, v in table.items() if k in options}
    if settings.get("send_key_locally") is True and (provider not in LOCAL_PROVIDERS or custom):
        raise RoutingError(f"[{job}] send_key_locally: {SEND_KEY_LOCALLY}")
    if cls is AnthropicConfig:
        settings = _anthropic_settings(job, model, settings)
    extra = {"name": provider} if cls is OpenAICompatConfig else {}
    config = _build(job, provider, cls, base_url, key_env, extra | settings)
    vision = table.get("vision")
    if vision is not None and type(vision) is not bool:
        raise RoutingError(f"[{job}] vision: must be true or false")
    acting, cu_model = _acting(job, provider, table)
    sends = table.get("sends", "ask")
    if "sends" in table and job != "planner":
        raise RoutingError(f"[{job}] sends: planner only")
    if sends not in ("ask", "never_ask"):
        raise RoutingError(f"[{job}] sends: must be ask or never_ask")
    return JobRoute(provider, model, config, custom, vision, acting=acting, cu_model=cu_model, sends=sends)


def _acting(job: str, provider: str, table: Mapping[str, Any]) -> tuple[str, str | None]:
    """vision-core: `acting` and `cu_model`, planner only; the computer-use path is Anthropic-first."""
    default = "vision" if job == "planner" and provider == "anthropic" else "ax"  # engine R3 item 4
    acting, cu_model = table.get("acting", default), _string(job, table, "cu_model")
    if ("acting" in table or cu_model is not None) and job != "planner":
        raise RoutingError(f"[{job}] acting and cu_model: planner only")
    if acting not in ("ax", "vision"):
        raise RoutingError(f"[{job}] acting: must be ax or vision")
    if acting == "vision" and provider != "anthropic":
        raise RoutingError(f"[{job}] acting = vision needs provider = anthropic (v1 is Anthropic-first)")
    if cu_model is not None:
        _model(job, provider, cu_model)
    return acting, cu_model


def _anthropic_settings(job: str, model: str, settings: dict[str, Any]) -> dict[str, Any]:
    """speed (ADR 0069): the planner's fast defaults; a thinking/effort pair the model rejects fails here."""
    filled = planner_defaults(model, settings) if job == "planner" else settings
    problem = check_combination(model, filled.get("thinking"), filled.get("effort"))
    if problem is not None:
        raise RoutingError(f"[{job}] {problem}")
    return filled


def _model(job: str, provider: str, model: str | None) -> str:
    if model is None:
        raise RoutingError(f"[{job}] model: required")
    ok = True
    try:
        check_model(model)
    except TypeError, ValueError:
        ok = False
    if not ok or (provider == "gemini" and not gemini.model_ok(model)):
        raise RoutingError(f"[{job}] model: must be a plain model name")
    return model


def _base_url(job: str, table: Mapping[str, Any], default: str,
              usual: Callable[[httpx.URL, bool], bool]) -> tuple[str, bool]:  # fmt: skip
    """The base URL and whether its host is a custom one (allowed only with allow_custom_host = true)."""
    given = _string(job, table, "base_url")
    base_url = default if given is None else given
    custom = table.get("allow_custom_host", False)
    if type(custom) is not bool:
        raise RoutingError(f"[{job}] allow_custom_host: must be true or false")
    parsed: tuple[httpx.URL, bool] | None = None
    try:
        parsed = http.check_base_url(base_url)
    except Exception:  # any rejection; the library's message is never used
        parsed = None
    if parsed is None:
        raise RoutingError(f"[{job}] base_url: {BAD_URL}")
    unusual = not usual(*parsed)
    if unusual and not custom:
        raise RoutingError(f"[{job}] base_url: {CUSTOM_HOST}")
    return base_url, unusual


def _usual_host(provider: str, url: httpx.URL, local: bool) -> bool:
    if provider in LOCAL_PROVIDERS:
        return local
    usual = httpx.URL(DEFAULT_URLS[provider])
    return url.scheme == "https" and url.host == usual.host and url.port is None


def _key_env(job: str, provider: str, key_env: str | None) -> str:
    prefix = f"HC_{provider.upper()}_"
    name = prefix + "KEY" if key_env is None else key_env
    ok = name.startswith(prefix) and re.fullmatch(r"[A-Z0-9_]+", name[len(prefix) :]) is not None
    if ok:
        try:
            http.check_key_env(name)
        except TypeError, ValueError:
            ok = False
    if not ok:
        raise RoutingError(f"[{job}] key_env: must be HC_{provider.upper()}_ followed by A-Z, 0-9 or _")
    return name


def _build(job: str, provider: str, cls: type[AdapterConfig], base_url: str, key_env: str,
           settings: dict[str, Any]) -> AdapterConfig:  # fmt: skip
    config: AdapterConfig | None = None
    try:
        config = cls(base_url=base_url, key_env=key_env, **settings)
    except Exception:  # any rejection by the adapter's own checks; its message is never used
        config = None
    if config is None:
        raise RoutingError(f"[{job}] settings rejected by the {provider} adapter")
    return config
