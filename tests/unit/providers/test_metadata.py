"""F089: provider-declared image support (contract section 1, rev 2 items 8, 9, 14). MockTransport only;
responses are shaped like the official doc examples. Anything odd is unknown (None), with no echo."""

import asyncio
import gzip
import json

import httpx
import pytest

from hc.providers import metadata
from hc.providers.metadata import lookup, plan_request
from unit.providers.check_helpers import (
    ANTHROPIC_CAPS,
    DUMMY_KEY,
    KEY_ENVS,
    Recorder,
    anthropic_caps,
    json_reply,
    mock_client,
    route,
)


@pytest.fixture(autouse=True)
def dummy_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for env in KEY_ENVS.values():
        monkeypatch.setenv(env, DUMMY_KEY)


def run(provider: str, recorder: Recorder, **settings: object) -> bool | None:
    return asyncio.run(lookup(route(provider, **settings), mock_client(recorder)))


ANTHROPIC_PATH = ("GET", "/v1/models/fake-claude-model")


@pytest.mark.parametrize(("supported", "expected"), [(True, True), (False, False)])
def test_anthropic_image_input(supported: bool, expected: bool) -> None:
    rec = Recorder({ANTHROPIC_PATH: json_reply(anthropic_caps(supported))})
    assert run("anthropic", rec) is expected
    (sent,) = rec.seen
    assert sent.headers["x-api-key"] == DUMMY_KEY
    assert sent.headers["anthropic-version"]
    assert str(sent.url) == "https://api.anthropic.com/v1/models/fake-claude-model"


def test_anthropic_null_capabilities_is_unknown() -> None:
    rec = Recorder({ANTHROPIC_PATH: json_reply({**ANTHROPIC_CAPS, "capabilities": None})})
    assert run("anthropic", rec) is None


OPENROUTER_PATH = ("GET", "/api/v1/models")


def openrouter(*entries: dict[str, object]) -> httpx.Response:
    return json_reply({"data": list(entries)})


def entry(model: str, *mods: str) -> dict[str, object]:
    return {"id": model, "architecture": {"input_modalities": list(mods), "output_modalities": ["text"]}}


def test_openrouter_input_modalities() -> None:
    other = entry("other/model", "text", "image")
    yes = Recorder({OPENROUTER_PATH: openrouter(other, entry("vendor/fake-model", "text", "image"))})
    no = Recorder({OPENROUTER_PATH: openrouter(other, entry("vendor/fake-model", "text"))})
    absent = Recorder({OPENROUTER_PATH: openrouter(other)})
    assert run("openrouter", yes) is True
    assert run("openrouter", no) is False
    assert run("openrouter", absent) is None
    assert yes.seen[0].headers["authorization"] == f"Bearer {DUMMY_KEY}"


def test_openrouter_duplicate_entry_is_unknown() -> None:
    model = "vendor/fake-model"
    rec = Recorder({OPENROUTER_PATH: openrouter(entry(model, "image"), entry(model, "image"))})
    assert run("openrouter", rec) is None


OLLAMA_PATH = ("POST", "/api/show")


@pytest.mark.parametrize(("caps", "expected"), [(["completion", "vision"], True), (["completion"], False)])
def test_ollama_show_capabilities(caps: list[str], expected: bool) -> None:
    rec = Recorder({OLLAMA_PATH: json_reply({"capabilities": caps, "details": {}})})
    assert run("ollama", rec) is expected
    (sent,) = rec.seen
    assert str(sent.url) == "http://localhost:11434/api/show"
    assert json.loads(sent.content) == {"model": "llama3.2:3b"}
    assert "authorization" not in sent.headers  # local: no key unless send_key_locally


LMSTUDIO_PATH = ("GET", "/api/v1/models")


def lm(*models: dict[str, object]) -> httpx.Response:
    return json_reply({"models": list(models)})


def test_lmstudio_capabilities_vision() -> None:
    yes = Recorder(
        {LMSTUDIO_PATH: lm({"key": "vendor/fake-lm", "type": "llm", "capabilities": {"vision": True}})}
    )
    no = Recorder(
        {LMSTUDIO_PATH: lm({"key": "vendor/fake-lm", "type": "llm", "capabilities": {"vision": False}})}
    )
    bare = Recorder({LMSTUDIO_PATH: lm({"key": "vendor/fake-lm", "type": "embedding"})})
    assert run("lmstudio", yes) is True
    assert run("lmstudio", no) is False
    assert run("lmstudio", bare) is None
    assert str(yes.seen[0].url) == "http://localhost:1234/api/v1/models"


@pytest.mark.parametrize("provider", ["openai", "gemini", "vllm"])
def test_no_declared_metadata_means_no_request(provider: str) -> None:
    rec = Recorder()
    assert run(provider, rec) is None
    assert rec.seen == []


@pytest.mark.parametrize(
    "reply",
    [
        json_reply(anthropic_caps(True), status=401),
        json_reply(anthropic_caps(True), status=404),
        json_reply(anthropic_caps(True), status=500),
        httpx.Response(200, content=b"not json", headers={"content-type": "application/json"}),
        json_reply(anthropic_caps("yes")),
        json_reply({**ANTHROPIC_CAPS, "capabilities": {"image_input": True}}),
        json_reply({**ANTHROPIC_CAPS, "capabilities": ["image_input"]}),
        json_reply([anthropic_caps(True)]),
        httpx.Response(200, content=json.dumps(anthropic_caps(True)).encode(),
                       headers={"content-type": "text/html"}),
        httpx.Response(200, content=gzip.compress(json.dumps(anthropic_caps(True)).encode()),
                       headers={"content-type": "application/json", "content-encoding": "gzip"}),
        httpx.Response(302, headers={"location": "https://evil.example/v1/models/x"}),
    ],
)  # fmt: skip
def test_hostile_or_odd_responses_are_unknown(reply: httpx.Response) -> None:
    rec = Recorder({ANTHROPIC_PATH: reply})
    assert run("anthropic", rec) is None
    assert len(rec.seen) == 1  # a redirect is never followed


def test_body_over_cap_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(metadata, "MAX_BODY_BYTES", 64)
    body = json.dumps({**anthropic_caps(True), "pad": "x" * 200}).encode()
    rec = Recorder(
        {ANTHROPIC_PATH: httpx.Response(200, content=body, headers={"content-type": "application/json"})}
    )
    assert run("anthropic", rec) is None


def test_default_cap_is_eight_mib() -> None:
    assert metadata.MAX_BODY_BYTES == 8 * 1024 * 1024
    assert metadata.LOOKUP_TIMEOUT_S == 2.0


def test_transport_error_is_unknown_without_echo(capsys: pytest.CaptureFixture[str]) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url} with {DUMMY_KEY}")

    assert asyncio.run(lookup(route("anthropic"), mock_client(Recorder({ANTHROPIC_PATH: boom})))) is None
    captured = capsys.readouterr()
    assert DUMMY_KEY not in captured.out + captured.err


@pytest.mark.parametrize(
    ("model", "path"),
    [
        ("a/b", "/v1/models/a%2Fb"),
        ("a?b", "/v1/models/a%3Fb"),
        ("a#b", "/v1/models/a%23b"),
        ("a%2Fb", "/v1/models/a%252Fb"),
        ("..", None),
        (".", None),
        ("", None),
        ("a\x00b", None),
        ("a\nb", None),
        ("a\x7fb", None),
    ],
)
def test_anthropic_model_is_one_encoded_segment(model: str, path: str | None) -> None:
    planned = plan_request(route("anthropic"), model)
    if path is None:
        assert planned is None
    else:
        assert planned is not None
        assert planned.url.raw_path.decode("ascii") == path
        assert planned.url.host == "api.anthropic.com"


def test_unsafe_model_makes_no_request() -> None:
    rec = Recorder()
    got = asyncio.run(metadata.lookup_model(route("anthropic"), "..", mock_client(rec)))
    assert got is None and rec.seen == []


@pytest.mark.parametrize(
    ("provider", "base", "expected"),
    [
        ("ollama", "http://localhost:11434/v1", "http://localhost:11434/api/show"),
        ("ollama", "http://localhost:11434/v1/", "http://localhost:11434/api/show"),
        ("ollama", "http://127.0.0.1:9999/v1", "http://127.0.0.1:9999/api/show"),
        ("lmstudio", "http://localhost:1234/v1", "http://localhost:1234/api/v1/models"),
        ("lmstudio", "http://localhost:1234/x/v1", "http://localhost:1234/x/api/v1/models"),
        ("lmstudio", "http://localhost:1234/v1x", "http://localhost:1234/v1x/api/v1/models"),
    ],
)
def test_local_root_strips_only_trailing_v1(provider: str, base: str, expected: str) -> None:
    custom = {"allow_custom_host": True} if "127.0.0.1" in base else {}
    planned = plan_request(route(provider, base_url=base, **custom), "m")
    assert planned is not None
    assert str(planned.url) == expected
    base_url = httpx.URL(base)
    assert (planned.url.scheme, planned.url.host, planned.url.port) == (
        base_url.scheme, base_url.host, base_url.port)  # fmt: skip


def test_planned_request_repr_has_no_key() -> None:
    planned = plan_request(route("anthropic"), "fake-claude-model")
    assert planned is not None
    assert DUMMY_KEY not in repr(planned)


# --- F089 security review LOWs 2 and 4 --------------------------------------------------------------------

ODD_BASES = ["https://api.anthropic.com/%C3%A9", "https://api.anthropic.com/a%23x", "https://api.anthropic.com/a%3Fb"]


@pytest.mark.parametrize("base", ODD_BASES)
def test_encoded_base_paths_never_crash_and_stay_paths(base: str) -> None:
    rec = Recorder()
    got = asyncio.run(lookup(route("anthropic", base_url=base), mock_client(rec)))
    assert got is None  # the mock knows only the plain path: unknown, no crash
    for sent in rec.seen:
        assert sent.url.query == b"" and sent.url.fragment == ""
        assert sent.url.raw_path.startswith(httpx.URL(base).raw_path)


@pytest.mark.parametrize("base", ODD_BASES)
def test_plan_request_keeps_the_encoded_base_path(base: str) -> None:
    planned = plan_request(route("anthropic", base_url=base), "fake-claude-model")
    assert planned is not None
    raw = httpx.URL(base).raw_path.decode("ascii")
    assert planned.url.raw_path.decode("ascii") == raw + "/v1/models/fake-claude-model"


@pytest.mark.parametrize("provider", ["openrouter", "ollama", "lmstudio"])
def test_encoded_base_paths_for_other_providers(provider: str) -> None:
    host = {"openrouter": "https://openrouter.ai", "ollama": "http://localhost:11434",
            "lmstudio": "http://localhost:1234"}[provider]  # fmt: skip
    for suffix in ("/a%3Fb/v1", "/a%23x/v1", "/%C3%A9/v1"):
        custom = {"allow_custom_host": True} if provider == "openrouter" else {}
        planned = plan_request(route(provider, base_url=host + suffix, **custom), "m")
        assert planned is not None
        assert planned.url.query == b"" and planned.url.fragment == ""
        prefix = suffix if provider == "openrouter" else suffix.removesuffix("/v1")
        assert planned.url.raw_path.decode("ascii").startswith(prefix + "/")


@pytest.mark.parametrize("base", ODD_BASES)
def test_adapter_endpoint_keeps_the_encoded_base_path(base: str) -> None:
    from hc.providers.http_common import endpoint

    url = endpoint(httpx.URL(base), "v1/messages")
    assert url.raw_path.decode("ascii") == httpx.URL(base).raw_path.decode("ascii") + "/v1/messages"
    assert url.query == b"" and url.fragment == ""


def test_plan_request_errors_are_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: object, **__: object) -> None:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(metadata, "plan_request", boom)
    rec = Recorder()
    assert asyncio.run(lookup(route("anthropic"), mock_client(rec))) is None and rec.seen == []


def test_duplicate_json_keys_are_unknown() -> None:
    body = b'{"id": "fake-claude-model", "capabilities": {"image_input": {"supported": false, "supported": true}}}'
    reply = httpx.Response(200, content=body, headers={"content-type": "application/json"})
    assert run("anthropic", Recorder({ANTHROPIC_PATH: reply})) is None
    nested = b'{"capabilities": {"image_input": {"supported": true}}, "capabilities": null}'
    reply = httpx.Response(200, content=nested, headers={"content-type": "application/json"})
    assert run("anthropic", Recorder({ANTHROPIC_PATH: reply})) is None
