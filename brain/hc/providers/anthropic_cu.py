"""The Anthropic computer-use adapter (design note § 0, § 8, § 9): the Messages API with the computer use
   toolset.

Docs read 2026-12-23 (https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool):
- the toolset entry is `{"type": "computer_toolset_20260801"}`; "The request needs no beta header"; it rejects
  `name`, `display_width_px`, `display_height_px`, `display_number`, `enable_zoom`; it takes `cache_control`;
- Claude calls members as `tool_use` blocks with `"toolset_name": "computer"`; every `tool_result` answering
  one must echo `"toolset_name": "computer"`; only `text` and `image` content in a result; custom tools may be
  listed in the same `tools` array (dispatch on the pair (toolset_name, name));
- caching: one breakpoint after the system prompt and tool definitions, up to three more on the latest turns'
  last `tool_result`, moved forward every turn (four at most);
- preserved thinking: removing a screenshot "invalidates every later thinking block already in the history. A
  request that includes those blocks can get a 400 error", unless the first pruned request and every later one
  sends the `thinking-binding-controls-2026-08-01` beta header with `thinking.type: "adaptive"` and
  `thinking.block_binding.prefix_mismatch_behavior: "drop_block"`. We keep the last `keep_images` screenshots
  (cost; human 2026-12-23) and replace older ones with a short text placeholder, so we send exactly that.
  Default model `claude-sonnet-5-6` (in the toolset's supported list); `output_config.effort` is sent when
  set.

vision-speed (ADR 0077): the route hands the adapter the run pool's planner client (same provider and base
URL), so every turn reuses one warmed keep-alive connection instead of a new TCP + TLS handshake per call.

Model roles (ADR 0086): the provider is the planner role's; `recovery` (built by the route) is the same
connection with the recovery model and effort RECOVERY_EFFORT, taken over by the loop only after repeated
failure (hc.cu.escalate). `role` names which one a provider is, for the cost line and `cu_end`.

Security (spec S-11): the key comes from the environment on every call and goes only in `x-api-key`; error
bodies are never echoed (an allow-listed error type only). Nothing here logs.
"""

import copy
import dataclasses
import json
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Any

import httpx

from hc.core.clock import SystemClock
from hc.providers import http_common as http
from hc.providers import pool
from hc.providers.anthropic_cu_stream import CuStreamReader, Item
from hc.providers.anthropic_events import END_EVENTS, describe_error_body
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuContent, CuImage, CuResult, CuTurn, CuUsage
from hc.providers.cu_tools import SCHEMAS
from hc.providers.http_stream import HTTPStream

TOOLSET = {"type": "computer_toolset_20260801"}
PRUNE_BETA = "thinking-binding-controls-2026-08-01"
DEFAULT_MODEL = "claude-sonnet-5-6"
RECOVERY_EFFORT = "medium"  # ADR 0086: the recovery model thinks more (the docs' default effort)
PLACEHOLDER = "[an earlier screenshot, removed to save space]"
ERROR_TYPES = frozenset({"invalid_request_error", "authentication_error", "permission_error",
                         "not_found_error", "request_too_large", "rate_limit_error", "api_error",
                         "overloaded_error"})  # fmt: skip
EXTRAS: tuple[dict[str, Any], ...] = SCHEMAS  # ADR 0076: the direct routes (hc.cu.extras)


@dataclass(frozen=True, slots=True)
class AnthropicCuConfig:
    base_url: str = "https://api.anthropic.com"
    key_env: str = field(default="HC_ANTHROPIC_KEY", repr=False)
    model: str = DEFAULT_MODEL
    anthropic_version: str = "2023-06-01"
    max_tokens: int = 4096
    effort: str | None = "low"
    keep_images: int = 2
    connect_s: float = 5
    read_s: float = 60
    total_s: float = 120  # Release 2: a streamed reply's whole-turn deadline
    send_key_locally: bool = False
    streamed: bool = True  # Release 2: the loop reads the reply as a stream and runs each call as it lands

    def __post_init__(self) -> None:
        http.check_connection(
            self.base_url, self.key_env, self.connect_s, self.read_s, self.total_s, self.send_key_locally
        )
        if type(self.keep_images) is not int or not 1 <= self.keep_images <= 10:
            raise ValueError("keep_images must be 1 to 10")


@dataclass
class History:
    system: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    pruned: bool = False  # once true, every later request carries the drop_block controls


def _image(media_type: str, data: str) -> dict[str, Any]:
    return {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}}


def render_result(result: CuResult) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if result.text:
        content.append({"type": "text", "text": result.text})
    if result.image is not None:
        content.append(_image(result.image.media_type, result.image.data))
    block: dict[str, Any] = {"type": "tool_result", "tool_use_id": result.tool_id,
                             "content": content or [{"type": "text", "text": "ok"}]}  # fmt: skip
    if result.toolset is not None:
        block["toolset_name"] = result.toolset
    if result.is_error:
        block["is_error"] = True
    return block


def render(content: CuContent) -> list[dict[str, Any]]:
    """Results first (the API wants every tool_result before other content), then the text, then the image
    (the docs: instruction text before the screenshot improves click accuracy)."""
    blocks = [render_result(r) for r in content.results]
    if content.text:
        blocks.append({"type": "text", "text": content.text})
    if content.image is not None:
        blocks.append(_image(content.image.media_type, content.image.data))
    return blocks


def _image_slots(messages: list[dict[str, Any]]) -> list[tuple[list[dict[str, Any]], int]]:
    """(container list, index) of every image block in user messages, oldest first."""
    slots = []
    for message in messages:
        if message["role"] != "user" or not isinstance(message["content"], list):
            continue
        for block in message["content"]:
            if block.get("type") == "image":
                slots.append((message["content"], message["content"].index(block)))
            elif block.get("type") == "tool_result":
                inner = block.get("content")
                for i, part in enumerate(inner if isinstance(inner, list) else []):
                    if part.get("type") == "image":
                        slots.append((inner, i))
    return slots


def prune(history: History, keep: int) -> None:
    slots = _image_slots(history.messages)
    for container, index in slots[: max(0, len(slots) - keep)]:
        container[index] = {"type": "text", "text": PLACEHOLDER}
        history.pruned = True


def request_body(history: History, config: AnthropicCuConfig) -> dict[str, Any]:
    tools: list[dict[str, Any]] = [
        dict(TOOLSET),
        *(copy.deepcopy(e) for e in sorted(EXTRAS, key=lambda e: e["name"])),
    ]
    tools[-1]["cache_control"] = {"type": "ephemeral"}  # breakpoint 1: the toolset + extras (frozen)
    messages = copy.deepcopy(history.messages)
    marked = 0
    for message in reversed(messages):  # breakpoints 3-4: the last block of the two latest user turns
        if message["role"] == "user" and isinstance(message["content"], list) and message["content"]:
            message["content"][-1]["cache_control"] = {"type": "ephemeral"}
            marked += 1
            if marked == 2:
                break
    body: dict[str, Any] = {
        "model": config.model, "max_tokens": config.max_tokens, "tools": tools, "messages": messages,
        "system": [{"type": "text", "text": history.system, "cache_control": {"type": "ephemeral"}}],
    }  # fmt: skip
    if config.effort is not None:
        body["output_config"] = {"effort": config.effort}
    if history.pruned:
        body["thinking"] = {"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}}
    return body


def parse_turn(data: Any, model_ms: float) -> tuple[CuTurn, list[dict[str, Any]]]:
    """The turn and the assistant content to keep verbatim (thinking blocks included)."""
    if not isinstance(data, dict) or not isinstance(data.get("content"), list):
        raise ProviderError("the computer-use answer was malformed")
    content = data["content"]
    calls = tuple(b for b in content if isinstance(b, dict) and b.get("type") == "tool_use")
    text = "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    raw_usage = data.get("usage")
    u: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
    usage = CuUsage(*(int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                    "cache_creation_input_tokens")))  # fmt: skip
    raw_stop = data.get("stop_reason")
    stop = raw_stop if isinstance(raw_stop, str) else "end_turn"
    return CuTurn(calls=calls, text=text, stop_reason=stop, usage=usage, model_ms=model_ms), content


class AnthropicCuProvider:
    name = "anthropic"

    def __init__(self, config: AnthropicCuConfig, *, client: httpx.AsyncClient | None = None) -> None:
        url, self._local = http.check_base_url(config.base_url)
        self._url = http.endpoint(url, "v1/messages")
        self._config, self._client = config, client
        self.model = config.model
        self.role = "planner"
        self.recovery: AnthropicCuProvider | None = None  # ADR 0086: set by hc.session.planner_route
        self.escalate_after = 2
        self._core: HTTPStream | None = None
        if config.streamed:  # Release 2: hc.cu.streamed reads `step_stream` instead of `step`
            timeout = http.request_timeout(config.connect_s, config.read_s)
            try:
                self._core = HTTPStream(self._url, clock=SystemClock(), client=client,
                                        new_client=lambda: http.new_client(config.connect_s, config.read_s),
                                        total_s=config.total_s, describe=describe_error_body,
                                        end_events=END_EVENTS, timeout=timeout)  # fmt: skip
            except ValueError, TypeError:  # a client the stream core refuses: the whole-reply call stays
                self._core = None
        self.streams = self._core is not None

    def for_role(self, role: str, model: str, effort: str | None) -> AnthropicCuProvider:
        """The same connection and client with another model (ADR 0086)."""
        other = AnthropicCuProvider(dataclasses.replace(self._config, model=model, effort=effort),
                                    client=self._client)  # fmt: skip
        other.role = role
        return other

    def __repr__(self) -> str:
        return f"AnthropicCuProvider(model={self.model!r})"

    def new_history(self, system: str) -> History:
        return History(system=system)

    def _headers(self, history: History) -> dict[str, str]:
        cfg = self._config
        headers, problem = http.auth_headers(cfg.key_env, local=self._local,
                                             send_key_locally=cfg.send_key_locally,
                                             header="x-api-key")  # fmt: skip
        if problem is not None:
            raise ProviderError(problem)
        headers |= {"anthropic-version": cfg.anthropic_version, "content-type": "application/json"}
        if history.pruned:
            headers["anthropic-beta"] = PRUNE_BETA
        return headers

    async def step_stream(self, history: History, content: CuContent) -> AsyncGenerator[Item]:
        """Release 2: the same request with `"stream": true`. Yields each tool call (a dict) as soon as its
        JSON is complete, then the turn; the assistant message joins the history only at the clean end (a
        cut stream leaves the history as it was before this reply, with the user turn appended)."""
        history.messages.append({"role": "user", "content": render(content)})
        prune(history, self._config.keep_images)
        if self._core is None:
            raise ProviderError("computer-use streaming is off")
        body = request_body(history, self._config) | {"stream": True}
        payload = json.dumps(body, separators=(",", ":")).encode()

        def prepare() -> tuple[dict[str, str], bytes]:
            headers = self._headers(history)
            headers.pop("content-type", None)  # the stream core sends its own Content-Type and Accept
            return headers, payload

        reader = CuStreamReader()
        async for item in self._core.stream(prepare, reader):
            if isinstance(item, CuTurn):
                history.messages.append({"role": "assistant", "content": reader.content})
            yield item

    async def point(self, system: str, text: str, image: CuImage) -> CuTurn:
        """R3 (§ 10.7): one vision point request (hc.providers.anthropic_point): no tools, a short answer."""
        from hc.providers import anthropic_point

        return await anthropic_point.ask(self, system, text, image)

    async def step(self, history: History, content: CuContent) -> CuTurn:
        history.messages.append({"role": "user", "content": render(content)})
        prune(history, self._config.keep_images)
        cfg = self._config
        headers = self._headers(history)
        payload = json.dumps(request_body(history, cfg), separators=(",", ":")).encode()
        client = self._client or http.new_client(cfg.connect_s, cfg.read_s)
        if self._client is not None:
            if client.is_closed:
                raise ProviderError(http.CLIENT_CLOSED)
            await pool.settle(client)  # vision-speed (ADR 0077): reuse the press's warmed connection
        start = time.monotonic()
        try:
            response = await client.post(self._url, content=payload, headers=headers)
            raw = await response.aread()
        except httpx.HTTPError as err:
            raise ProviderError(http.transport_message(err)) from None
        finally:
            if self._client is None:
                await client.aclose()
        model_ms = (time.monotonic() - start) * 1000
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if response.status_code != 200:
            kind = data.get("error", {}).get("type") if isinstance(data, dict) else None
            raise ProviderError(
                f"computer-use request failed ({kind if kind in ERROR_TYPES else response.status_code})"
            )
        turn, assistant = parse_turn(data, model_ms)
        history.messages.append({"role": "assistant", "content": assistant})
        return turn
