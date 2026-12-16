"""Anthropic Messages stream events to `Chunk`s (F085, docs/sprints/F085.md rev 2; ADR 0005).

Docs checked 2026-12-16:
- Streaming events (`message_start`, `content_block_start`/`_delta`/`_stop`, `message_delta`,
  `message_stop`, `ping`, `error`; delta types `text_delta`, `input_json_delta`, `thinking_delta`,
  `signature_delta`; the SSE event name always equals the data's `type`; "new event types may be added,
  and your code should handle unknown event types gracefully"):
  https://platform.claude.com/docs/en/build-with-claude/streaming
- Versioning ("Add new variants to enum-like output values (for example, streaming event types)"):
  https://platform.claude.com/docs/en/api/versioning
- Stop reasons (`end_turn`, `max_tokens`, `stop_sequence`, `tool_use`, `pause_turn`, `refusal`,
  `model_context_window_exceeded`): https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons
- Error types (`invalid_request_error` 400 … `conflict_error` 409 … `overloaded_error` 529, plus
  `timeout_error`; the body is `{"type": "error", "error": {"type", "message"}, "request_id"}`):
  https://platform.claude.com/docs/en/api/errors
- Citations stream as `citations_delta`: https://platform.claude.com/docs/en/build-with-claude/citations

Rules:
- an unknown event name is ignored without decoding or logging its data (ADR 0005); it still counts
  against the per-feed event cap and the deadline in `http_stream`;
- a known event must carry an `event:` name equal to its data's `type`;
- only `text_delta` text is yielded, empty text never; other delta types (thinking, signature, tool input
  JSON, citations, and any new type) are skipped; text in `content_block_start` is ignored;
- every event except `ping` and `error` must come after one `message_start`;
- `stop_reason`: `end_turn`/`stop_sequence` ok; `max_tokens`/`model_context_window_exceeded` give one final
  empty truncated chunk, emitted only at `message_stop`; `refusal` is "provider stopped the response";
  `tool_use`, `pause_turn` and anything else are errors (this adapter sends no tools);
- an `error` event names its type only from ERROR_TYPES, never the message text.
"""

import contextlib
from typing import Any

from hc.providers.base import Chunk, ProviderError
from hc.providers.http_stream import ENDED_EARLY, EVENT_TYPE, MID_STREAM, SHAPE, ChunkCounter, decode_object
from hc.providers.sse import SSEEvent

KNOWN_EVENTS = frozenset({"message_start", "content_block_start", "content_block_delta", "content_block_stop",
                          "message_delta", "message_stop", "ping", "error"})  # fmt: skip
ERROR_TYPES = frozenset({"invalid_request_error", "authentication_error", "permission_error",
                         "not_found_error", "conflict_error", "request_too_large", "rate_limit_error",
                         "api_error", "overloaded_error", "billing_error", "timeout_error"})  # fmt: skip
OK_STOPS = frozenset({"end_turn", "stop_sequence"})
TRUNCATING_STOPS = frozenset({"max_tokens", "model_context_window_exceeded"})
END_EVENTS = frozenset({"message_stop"})

STOPPED = "provider stopped the response"
STOP_REASON = "unexpected stop reason"


def error_type(obj: object) -> str | None:
    """`error.type` from a decoded error event or body, only when it is on the allowlist."""
    error = obj.get("error") if isinstance(obj, dict) else None
    kind = error.get("type") if isinstance(error, dict) else None
    return kind if type(kind) is str and kind in ERROR_TYPES else None


def describe_error_body(body: bytes) -> str | None:
    """The `HTTP <status>` detail for an error body: the allowlisted error type, or nothing."""
    obj: object = None
    with contextlib.suppress(ProviderError, UnicodeDecodeError, RecursionError):  # not JSON, cut, too deep
        obj = decode_object(body.decode("utf-8"))
    return error_type(obj)


class AnthropicReader:
    def __init__(self) -> None:
        self._chunks = ChunkCounter()
        self._started = False
        self._truncated = False
        self.done = False

    def read(self, event: SSEEvent) -> list[Chunk]:
        name = event.event
        if name is None:
            raise ProviderError(EVENT_TYPE)
        if name not in KNOWN_EVENTS:
            return []  # ADR 0005: not decoded, not logged; already counted by the core
        obj = decode_object(event.data)
        if obj.get("type") != name:
            raise ProviderError(EVENT_TYPE)
        if name == "error":
            kind = error_type(obj)
            raise ProviderError(MID_STREAM + (f" ({kind})" if kind is not None else ""))
        if name == "ping":
            return []
        if name == "message_start":
            if self._started:
                raise ProviderError(SHAPE)
            self._started = True
            return []
        if not self._started:
            raise ProviderError(SHAPE)
        if name == "content_block_delta":
            return self._delta(obj)
        if name == "message_delta":
            self._stop_reason(obj)
        elif name == "message_stop":
            self.done = True
            return [self._chunks.chunk("", truncated=True)] if self._truncated else []
        return []  # content_block_start (its text is ignored) and content_block_stop

    def end(self) -> list[Chunk]:
        raise ProviderError(ENDED_EARLY)

    def _delta(self, obj: dict[str, Any]) -> list[Chunk]:
        delta = obj.get("delta")
        if not isinstance(delta, dict) or not isinstance(delta.get("type"), str):
            raise ProviderError(SHAPE)
        if delta["type"] != "text_delta":
            return []
        text = delta.get("text")
        if not isinstance(text, str):
            raise ProviderError(SHAPE)
        return [self._chunks.chunk(text)] if text else []

    def _stop_reason(self, obj: dict[str, Any]) -> None:
        delta = obj.get("delta")
        if not isinstance(delta, dict):
            raise ProviderError(SHAPE)
        reason = delta.get("stop_reason")
        if reason is None:
            return
        if type(reason) is not str:
            raise ProviderError(STOP_REASON)
        if reason in OK_STOPS:
            return
        if reason in TRUNCATING_STOPS:
            self._truncated = True
            return
        raise ProviderError(STOPPED if reason == "refusal" else STOP_REASON)
