"""Provider-declared image support (F089, docs/sprints/F089.md section 1 and rev 2 items 8, 9, 10).

Only where an official API exposes it (docs checked 2026-12-17):
- anthropic: `GET {base}/v1/models/{model}` -> `capabilities.image_input.supported`; `capabilities: null`
  is unknown. https://platform.claude.com/docs/en/api/models/retrieve
- openrouter: `GET {base}/models` (Bearer key: the reference lists auth as required) -> the one entry of
  `data` whose `id` is the model, `architecture.input_modalities` holds "image".
  https://openrouter.ai/docs/api/api-reference/models/get-models
- ollama: `POST {root}/api/show` `{"model": m}` -> `capabilities` holds "vision".
  https://docs.ollama.com/api-reference/show-model-details
- lmstudio: `GET {root}/api/v1/models` -> the one entry of `models` whose `key` is the model,
  `capabilities.vision`; no `capabilities` is unknown. https://lmstudio.ai/docs/developer/rest/list
- openai, gemini and vllm declare nothing (https://developers.openai.com/api/reference/resources/models,
  https://aistudio.google.com/api-reference/models): no request, unknown.

`root` is the base URL with only a trailing `/v1` removed; the request's scheme, host and port must equal
the adapter's. The request goes through the job's pool-issued client only (`pool.check_client`), with the
key exactly as the adapter sends it, no redirects, LOOKUP_TIMEOUT_S in total, an identity body of at most
MAX_BODY_BYTES with an `application/json` content type, and strict types at every level. Anything else is
None (unknown). Nothing from a response, URL or key is ever logged, raised or kept, beyond one bool.
"""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from hc.providers import http_common as http
from hc.providers.anthropic import AnthropicConfig
from hc.providers.pool import check_client
from hc.providers.routing_config import JobRoute

__all__ = ["LOOKUP_TIMEOUT_S", "MAX_BODY_BYTES", "Planned", "lookup", "lookup_model", "plan_request"]

LOOKUP_TIMEOUT_S = 2.0
MAX_BODY_BYTES = 8 * 1024 * 1024
_JSON = "application/json"

type Extract = Callable[[Any, str], bool | None]


@dataclass(frozen=True, slots=True)
class Planned:
    method: str
    url: httpx.URL
    headers: dict[str, str] = field(repr=False)  # may hold the key
    body: bytes | None
    extract: Extract = field(repr=False)


def _segment(model: str) -> str | None:
    """The model as one percent-encoded path segment; None for a name that can't be one."""
    if not model or model in (".", "..") or any(ord(c) < 0x20 or ord(c) == 0x7F for c in model):
        return None
    return quote(model, safe="")


def _base_raw(url: httpx.URL) -> str:
    """The base URL's path exactly as encoded (never decoded: `%3F` must not turn into a query)."""
    return url.raw_path.decode("ascii").rstrip("/")


def _at(base: httpx.URL, raw: str) -> httpx.URL | None:
    """`base` with the already-encoded path `raw`; None if httpx would change it in any way."""
    url = base.copy_with(raw_path=raw.encode("ascii"))
    if url.raw_path.decode("ascii") != raw or url.query or url.fragment:
        return None
    return url


def _root_raw(url: httpx.URL) -> str:
    """The encoded base path with only a trailing `/v1` removed (ollama and lmstudio native APIs)."""
    return _base_raw(url).removesuffix("/v1")


def _same_origin(a: httpx.URL, b: httpx.URL) -> bool:
    return (a.scheme, a.host, a.port) == (b.scheme, b.host, b.port)


def plan_request(route: JobRoute, model: str) -> Planned | None:
    """The one request that asks the route's provider about `model`, or None (no request: unknown)."""
    config = route.adapter_config
    if config is None or _segment(model) is None:
        return None
    base, local = http.check_base_url(config.base_url)
    provider = route.provider_name
    planned = _plan(provider, model, base, config)
    if planned is None or not _same_origin(planned.url, base):
        return None
    bearer = provider != "anthropic"
    header, prefix = ("Authorization", "Bearer ") if bearer else ("x-api-key", "")
    send_locally = config.send_key_locally
    headers, problem = http.auth_headers(config.key_env, local=local, send_key_locally=send_locally,
                                         header=header, prefix=prefix)  # fmt: skip
    if problem is not None:
        return None
    headers.update(planned.headers)
    return Planned(planned.method, planned.url, headers, planned.body, planned.extract)


def _plan(provider: str, model: str, base: httpx.URL, config: Any) -> Planned | None:
    """Paths are built from the base's encoded path (`raw_path`); httpx must keep them byte for byte."""
    url: httpx.URL | None = None
    if provider == "anthropic" and isinstance(config, AnthropicConfig):
        url = _at(base, f"{_base_raw(base)}/v1/models/{_segment(model)}")
        headers = {"anthropic-version": config.anthropic_version}
        return None if url is None else Planned("GET", url, headers, None, _anthropic)
    if provider == "openrouter":
        url = _at(base, f"{_base_raw(base)}/models")
        return None if url is None else Planned("GET", url, {}, None, _openrouter)
    if provider == "ollama":
        url = _at(base, f"{_root_raw(base)}/api/show")
        body = json.dumps({"model": model}).encode()
        return None if url is None else Planned("POST", url, {"Content-Type": _JSON}, body, _ollama)
    if provider == "lmstudio":
        url = _at(base, f"{_root_raw(base)}/api/v1/models")
        return None if url is None else Planned("GET", url, {}, None, _lmstudio)
    return None  # openai, gemini, vllm: nothing declared


def _anthropic(obj: Any, model: str) -> bool | None:
    caps = obj.get("capabilities") if isinstance(obj, dict) else None
    image = caps.get("image_input") if isinstance(caps, dict) else None
    supported = image.get("supported") if isinstance(image, dict) else None
    return supported if type(supported) is bool else None


def _one(entries: object, field_name: str, model: str) -> dict[str, Any] | None:
    """The single dict entry whose `field_name` is the model; None for a non-list, a non-dict entry,
    no match or more than one match."""
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        return None
    matches = [e for e in entries if e.get(field_name) == model]
    return matches[0] if len(matches) == 1 else None


def _strings(value: object) -> list[str] | None:
    if isinstance(value, list) and all(type(v) is str for v in value):
        return value
    return None


def _openrouter(obj: Any, model: str) -> bool | None:
    entry = _one(obj.get("data") if isinstance(obj, dict) else None, "id", model)
    arch = entry.get("architecture") if entry is not None else None
    mods = _strings(arch.get("input_modalities")) if isinstance(arch, dict) else None
    return None if mods is None else "image" in mods


def _ollama(obj: Any, model: str) -> bool | None:
    caps = _strings(obj.get("capabilities")) if isinstance(obj, dict) else None
    return None if caps is None else "vision" in caps


def _lmstudio(obj: Any, model: str) -> bool | None:
    entry = _one(obj.get("models") if isinstance(obj, dict) else None, "key", model)
    caps = entry.get("capabilities") if entry is not None else None
    vision = caps.get("vision") if isinstance(caps, dict) else None
    return vision if type(vision) is bool else None


async def lookup(route: JobRoute, client: httpx.AsyncClient) -> bool | None:
    """Whether the route's model takes images, by the provider's own word; None when it can't say."""
    if route.model is None:
        return None
    return await lookup_model(route, route.model, client)


async def lookup_model(route: JobRoute, model: str, client: httpx.AsyncClient) -> bool | None:
    planned: Planned | None = None
    body: bytes | None = None
    try:  # anything at all that goes wrong, building the request included, is unknown; nothing is kept
        check_client(client)
        planned = plan_request(route, model)
        if planned is not None:
            async with asyncio.timeout(LOOKUP_TIMEOUT_S):
                body = await _fetch(client, planned)
    except Exception:
        body = None
    if planned is None or body is None:
        return None
    obj: Any = None
    try:
        obj = json.loads(body, object_pairs_hook=_no_duplicates)
    except ValueError, RecursionError:
        return None
    return planned.extract(obj, model)


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object with a key given twice is refused (ValueError): which value wins is parser-specific."""
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


async def _fetch(client: httpx.AsyncClient, planned: Planned) -> bytes | None:
    headers = {"Accept": _JSON, "Accept-Encoding": "identity", **planned.headers}
    timeout = httpx.Timeout(LOOKUP_TIMEOUT_S, pool=http.POOL_TIMEOUT_S)
    request = client.build_request(planned.method, planned.url, headers=headers, content=planned.body,
                                   timeout=timeout)  # fmt: skip
    try:
        response = await client.send(request, stream=True, follow_redirects=False)
        try:
            if response.status_code != 200 or not _json_type(response):
                return None
            http.check_encoding(response)  # identity only, so aiter_bytes inflates nothing
            data = bytearray()
            async for piece in response.aiter_bytes():
                data += piece
                if len(data) > MAX_BODY_BYTES:
                    return None
            return bytes(data)
        finally:
            await response.aclose()
    finally:
        client.cookies.clear()


def _json_type(response: httpx.Response) -> bool:
    kind = str(response.headers.get("content-type", ""))
    return kind.split(";", 1)[0].strip().lower() == _JSON
