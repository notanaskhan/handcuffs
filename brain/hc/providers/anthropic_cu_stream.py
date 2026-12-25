"""Release 2 item 1 (streamed plans): the computer-use reply read as a stream, one tool call at a time.

Docs read 2026-12-26 (https://platform.claude.com/docs/en/build-with-claude/streaming): a block opens with
`content_block_start` (its `content_block` carries every field but the streamed ones: a `tool_use` block's
`input` is `{}` there and arrives as `input_json_delta.partial_json` pieces, "partial JSON strings" whose
concatenation is the final input), grows by `content_block_delta` (`text_delta`, `thinking_delta`,
`signature_delta`, `input_json_delta`) and closes with `content_block_stop`; then `message_delta` (the stop
reason, cumulative usage) and `message_stop`. "New event types may be added": unknown events are ignored.

`CuStreamReader` is an `http_stream.EventReader`: it yields each `tool_use` block as a call dict the moment
its `content_block_stop` arrives (the model is still writing the next ones), and one `CuTurn` at
`message_stop`, with every call in order and the stop reason the loop judges (refusal, max_tokens, ...).
`content` is the assistant message to keep verbatim (thinking blocks with their signatures, redacted
thinking as it came). A tool input that isn't a JSON object (cut by max_tokens) becomes `{}`: the call is
still answered (the API wants a result for every tool_use) and its parse fails, halting the rest.
Nothing here logs; an error event names only an allow-listed type.
"""

import json
import time
from typing import Any

from hc.providers.anthropic_events import KNOWN_EVENTS, error_type
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuTurn, CuUsage
from hc.providers.http_stream import ENDED_EARLY, EVENT_TYPE, MID_STREAM, SHAPE, decode_object
from hc.providers.sse import SSEEvent

USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
MAX_BLOCKS = 256

Item = dict[str, Any] | CuTurn


class CuStreamReader:
    def __init__(self, started: float | None = None) -> None:
        self.started = time.monotonic() if started is None else started
        self.done = False
        self.content: list[dict[str, Any]] = []
        self.first_call_ms: float | None = None  # model call -> the first tool call complete
        self._open: dict[int, tuple[dict[str, Any], list[str]]] = {}
        self._calls: list[dict[str, Any]] = []
        self._usage: dict[str, int] = {}
        self._stop = "end_turn"
        self._began = False

    def read(self, event: SSEEvent) -> list[Item]:
        name = event.event
        if name is None:
            raise ProviderError(EVENT_TYPE)
        if name not in KNOWN_EVENTS:
            return []
        obj = decode_object(event.data)
        if obj.get("type") != name:
            raise ProviderError(EVENT_TYPE)
        if name == "error":
            kind = error_type(obj)
            raise ProviderError(MID_STREAM + (f" ({kind})" if kind is not None else ""))
        if name == "ping":
            return []
        if name == "message_start":
            if self._began:
                raise ProviderError(SHAPE)
            self._began = True
            message = obj.get("message")
            self._take_usage(message.get("usage") if isinstance(message, dict) else None)
            return []
        if not self._began:
            raise ProviderError(SHAPE)
        if name == "content_block_start":
            self._start(obj)
        elif name == "content_block_delta":
            self._delta(obj)
        elif name == "content_block_stop":
            return self._close(obj)
        elif name == "message_delta":
            delta = obj.get("delta")
            reason = delta.get("stop_reason") if isinstance(delta, dict) else None
            if isinstance(reason, str) and reason:
                self._stop = reason
            self._take_usage(obj.get("usage"))
        elif name == "message_stop":
            if self._open:
                raise ProviderError(SHAPE)
            self.done = True
            return [self.turn()]
        return []

    def end(self) -> list[Item]:
        raise ProviderError(ENDED_EARLY)

    def turn(self) -> CuTurn:
        text = "".join(b.get("text", "") for b in self.content if b.get("type") == "text")
        u = self._usage
        usage = CuUsage(*(u.get(k, 0) for k in USAGE_KEYS))
        ms = (time.monotonic() - self.started) * 1000
        return CuTurn(calls=tuple(self._calls), text=text, stop_reason=self._stop, usage=usage, model_ms=ms,
                      first_call_ms=self.first_call_ms or 0.0)  # fmt: skip

    def _index(self, obj: dict[str, Any]) -> int:
        index = obj.get("index")
        if type(index) is not int or not 0 <= index < MAX_BLOCKS:
            raise ProviderError(SHAPE)
        return index

    def _start(self, obj: dict[str, Any]) -> None:
        index, block = self._index(obj), obj.get("content_block")
        if not isinstance(block, dict) or not isinstance(block.get("type"), str) or index in self._open:
            raise ProviderError(SHAPE)
        self._open[index] = (dict(block), [])

    def _delta(self, obj: dict[str, Any]) -> None:
        index, delta = self._index(obj), obj.get("delta")
        if index not in self._open or not isinstance(delta, dict):
            raise ProviderError(SHAPE)
        block, parts = self._open[index]
        kind = delta.get("type")
        field = {"text_delta": "text", "thinking_delta": "thinking", "signature_delta": "signature",
                 "input_json_delta": "partial_json"}.get(kind if isinstance(kind, str) else "")  # fmt: skip
        piece = delta.get(field) if field is not None else None
        if field is None or not isinstance(piece, str):
            return  # citations and any new delta type: not ours to keep
        if field == "partial_json":
            parts.append(piece)
        else:
            block[field] = f"{block.get(field) or ''}{piece}"

    def _close(self, obj: dict[str, Any]) -> list[Item]:
        index = self._index(obj)
        if index not in self._open:
            raise ProviderError(SHAPE)
        block, parts = self._open.pop(index)
        self.content.append(block)
        if block["type"] != "tool_use":
            return []
        if parts or not isinstance(block.get("input"), dict):
            block["input"] = _object("".join(parts))
        self._calls.append(block)
        if self.first_call_ms is None:
            self.first_call_ms = (time.monotonic() - self.started) * 1000
        return [block]

    def _take_usage(self, usage: object) -> None:
        if isinstance(usage, dict):
            self._usage.update({k: v for k in USAGE_KEYS if type(v := usage.get(k)) is int and v >= 0})


def _object(raw: str) -> dict[str, Any]:
    if not raw.strip():
        return {}
    try:
        got = json.loads(raw)
    except ValueError, RecursionError:
        return {}
    return got if isinstance(got, dict) else {}
