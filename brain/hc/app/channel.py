"""The app channel codec (F101, ADR 0032; schema protocol/app/app-channel.schema.json, v1).

One JSON object per line: `{"v": 1, "type": ..., "body": {...}}`, no other keys, anywhere.
- app → brain: `task{id, text, app[, follows]}` (v1.1, F180: `id` is minted by the app; task-stream 1.12:
  `follows`, the running task's id, when the speech continues it: hc.session.follow_ups), `stop{}`, `bye{}`,
  (v1.2,
  F102) `listen{id, op, app}` for push-to-talk (`app` on `start` only), and (v1.4, F153) `confirm_view` /
  `confirm_reply` for the confirmation pop-up (hc.app.confirm_messages), and (1.15, ADR 0086)
  `speaking{on}`: Housefly's own voice started (true) or ended (false), so nothing acts on partial speech.
  There is no live, arm or consent field (F101 I5); F120 (1.5) adds none: Live comes only from the spawn
  (session_cmd.LIVE_ENV).
- brain → app: `state{seq, phase, mode, agent{id, name}, app{bundle_id, name} | null[, live_block]}` (a full
  snapshot each time; F120 1.5: `live_block` only when something keeps Live off; F188 1.6: `labels{sends,
  spends}`, the Sends and Spends labels the session's gate uses, exact bools), `ended{reason}` (F120:
  `live_refused`), (v1.1, F180) `progress` / `result` per task (hc.app.task_messages), and (v1.4,
  F153) `confirm_show` / `confirm_close` (hc.app.confirm_card).

Decoding is strict and total: anything that isn't exactly one of the three app messages raises ChannelError
(bad UTF-8 or JSON, duplicate keys, NaN/Infinity, a bool where an int belongs, an unknown type or key, a value
out of range, a line longer than MAX_LINE). The session treats that as a bug in the app and ends the tree
(fail closed). Encoding is canonical (sorted keys, no spaces) so the Swift side can compare bytes.
"""

import json
import re
from dataclasses import dataclass
from typing import Any, Final, Literal

from hc.app.confirm_messages import ConfirmReply, ConfirmView, decode_reply, decode_view

VERSION: Final = 1
MAX_LINE: Final = 64 * 1024  # bytes, without the newline
TASK_TEXT_MAX: Final = 2000
NAME_MAX: Final = 255
BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")
AGENT_ID = re.compile(r"agt_[A-Za-z0-9_-]{1,64}")
TASK_ID = re.compile(r"tsk_[A-Za-z0-9]{16,32}")
UTT_ID = re.compile(r"utt_[A-Za-z0-9]{16,32}")  # F102: minted by the app; also a valid v1 utterance_id

Phase = Literal["starting", "ready", "working", "stopping"]
Mode = Literal["rehearsal", "live"]
EndReason = Literal["stopped", "quit", "peer_lost", "error", "live_refused"]
LiveBlock = Literal["stop_gesture", "not_trusted", "unavailable"]  # F120 (1.4): what keeps Live off
ListenOp = Literal["start", "end", "cancel"]
LISTEN_OPS: Final = ("start", "end", "cancel")
PHASES: Final = ("starting", "ready", "working", "stopping")
MODES: Final = ("rehearsal", "live")
END_REASONS: Final = ("stopped", "quit", "peer_lost", "error", "live_refused")
LIVE_BLOCKS: Final = ("stop_gesture", "not_trusted", "unavailable")


class ChannelError(ValueError):
    """A line that isn't a valid app → brain message. The message names the problem, never the value."""


@dataclass(frozen=True, slots=True)
class Task:
    id: str  # tsk_ + 16..32 alphanumerics, minted by the app (F180)
    text: str
    app: str  # a bundle id
    follows: str | None = None  # task-stream (1.12): the running task this speech continues (app_tasks)


@dataclass(frozen=True, slots=True)
class Stop:
    pass


@dataclass(frozen=True, slots=True)
class Bye:
    pass


@dataclass(frozen=True, slots=True)
class Listen:
    """F102: push-to-talk for one utterance. The brain relays it; it never becomes a task by itself."""

    id: str
    op: ListenOp
    app: str | None  # the target bundle id on `start`; None otherwise


@dataclass(frozen=True, slots=True)
class Speaking:
    """1.15 (ADR 0086): Housefly's spoken answer or question started (`on`) or ended. Exact bool."""

    on: bool


AppMessage = Task | Stop | Bye | Listen | ConfirmView | ConfirmReply | Speaking


@dataclass(frozen=True, slots=True)
class AppInfo:
    bundle_id: str
    name: str


@dataclass(frozen=True, slots=True)
class LabelsInfo:
    """F188 (1.6): the Sends and Spends labels the session's gate uses."""

    sends: bool
    spends: bool


@dataclass(frozen=True, slots=True)
class State:
    seq: int
    phase: Phase
    mode: Mode
    agent_id: str
    agent_name: str
    app: AppInfo | None = None
    live_block: LiveBlock | None = None  # F120 (1.4): on the wire only when set
    labels: LabelsInfo | None = None  # F188 (1.6): the brain always sends it; optional for the decoder


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ChannelError("duplicate key")
        out[key] = value
    return out


def _no_constants(_: str) -> Any:
    raise ChannelError("NaN or Infinity")


def _exact(obj: Any, keys: set[str], where: str) -> dict[str, Any]:
    if not isinstance(obj, dict) or set(obj) != keys:
        raise ChannelError(f"{where}: wrong keys")
    return obj


def _text(value: Any, low: int, high: int, where: str) -> str:
    if not isinstance(value, str) or not low <= len(value) <= high:
        raise ChannelError(f"{where}: not a string of {low}..{high} characters")
    return value


def decode(line: bytes) -> AppMessage:
    """One line from the app (without its newline) → a message, or ChannelError."""
    if len(line) > MAX_LINE:
        raise ChannelError("line too long")
    try:
        raw = json.loads(line.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except UnicodeDecodeError as err:
        raise ChannelError("not UTF-8") from err
    except json.JSONDecodeError as err:
        raise ChannelError("not JSON") from err
    top = _exact(raw, {"v", "type", "body"}, "message")
    if type(top["v"]) is not int or top["v"] != VERSION:
        raise ChannelError("unsupported version")
    kind = top["type"]
    if kind == "task":
        raw_body = top["body"]
        extra = {"follows"} if isinstance(raw_body, dict) and "follows" in raw_body else set()
        keys = {"id", "text", "app"} | extra
        body = _exact(raw_body, keys, "task")
        task_id = body["id"]
        if not isinstance(task_id, str) or TASK_ID.fullmatch(task_id) is None:
            raise ChannelError("task.id: not a task id")
        text = _text(body["text"], 1, TASK_TEXT_MAX, "task.text")
        app = _text(body["app"], 1, NAME_MAX, "task.app")
        if BUNDLE.fullmatch(app) is None:
            raise ChannelError("task.app: not a bundle id")
        follows = body.get("follows")
        if "follows" in body and (not isinstance(follows, str) or TASK_ID.fullmatch(follows) is None
                                  or follows == task_id):  # fmt: skip
            raise ChannelError("task.follows: not a task id")
        return Task(id=task_id, text=text, app=app, follows=follows)
    if kind == "listen":
        return _listen(top["body"])
    if kind == "confirm_view":  # F153 (1.4): hc.app.confirm_messages
        return decode_view(_exact(top["body"], {"card", "state"}, "confirm_view"), ChannelError)
    if kind == "confirm_reply":
        body = _exact(top["body"], {"card", "action_id", "decision_id", "answer"}, "confirm_reply")
        return decode_reply(body, ChannelError)
    if kind == "speaking":
        on = _exact(top["body"], {"on"}, "speaking")["on"]
        if type(on) is not bool:
            raise ChannelError("speaking.on: not a bool")
        return Speaking(on=on)
    if kind == "stop":
        _exact(top["body"], set(), "stop")
        return Stop()
    if kind == "bye":
        _exact(top["body"], set(), "bye")
        return Bye()
    raise ChannelError("unknown type")


def _listen(raw: Any) -> Listen:
    body = _exact(raw, {"id", "op", "app"}, "listen")
    utt = body["id"]
    if not isinstance(utt, str) or UTT_ID.fullmatch(utt) is None:
        raise ChannelError("listen.id: not an utterance id")
    op = body["op"]
    if op not in LISTEN_OPS:
        raise ChannelError("listen.op: unknown")
    app = body["app"]
    if op == "start":
        app = _text(app, 1, NAME_MAX, "listen.app")
        if BUNDLE.fullmatch(app) is None:
            raise ChannelError("listen.app: not a bundle id")
    elif app is not None:
        raise ChannelError("listen.app: only on start")
    return Listen(id=utt, op=op, app=app)


def encode_line(kind: str, body: dict[str, Any]) -> bytes:
    text = json.dumps({"v": VERSION, "type": kind, "body": body}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)  # fmt: skip
    return (text + "\n").encode("utf-8")


def encode_state(state: State) -> bytes:
    if state.seq < 0 or state.phase not in PHASES or state.mode not in MODES:
        raise ValueError("invalid state")
    if state.live_block is not None and state.live_block not in LIVE_BLOCKS:
        raise ValueError("invalid live block")
    if AGENT_ID.fullmatch(state.agent_id) is None:
        raise ValueError("invalid agent id")
    app = None
    if state.app is not None:
        if BUNDLE.fullmatch(state.app.bundle_id) is None:
            raise ValueError("invalid bundle id")
        app = {"bundle_id": state.app.bundle_id, "name": state.app.name[:NAME_MAX] or "?"}
    agent = {"id": state.agent_id, "name": state.agent_name[:NAME_MAX] or "?"}
    body: dict[str, Any] = {"seq": state.seq, "phase": state.phase, "mode": state.mode, "agent": agent,
                            "app": app}  # fmt: skip
    if state.live_block is not None:
        body["live_block"] = state.live_block
    if state.labels is not None:
        if type(state.labels.sends) is not bool or type(state.labels.spends) is not bool:
            raise ValueError("invalid labels")
        body["labels"] = {"sends": state.labels.sends, "spends": state.labels.spends}
    return encode_line("state", body)


def encode_ended(reason: EndReason) -> bytes:
    if reason not in END_REASONS:
        raise ValueError("invalid reason")
    return encode_line("ended", {"reason": reason})
