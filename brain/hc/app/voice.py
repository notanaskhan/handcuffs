"""The brain's push-to-talk relay for an app tree (F102, ADR 0043; docs/sprints/F102.md § 2, Rev 2 to 3.1).

Between the app channel and the client, for one utterance at a time:
- app `listen{start}` is checked in a fixed order: the tree stopped (`stopped`), an utterance already active
  (`busy`), the [stt] route read at tree start (`stt_not_on_device` or
  `routing_unavailable`), a client that can listen (`no_client_voice`). A refusal is one `mic{refused}` and
  nothing else. F185 (ADR 0051): a running task no longer refuses a press; only the final transcript, sent
  by the app as a `task`, replaces that task (a press alone cancels nothing). Otherwise `listen{start}` goes
  to the client first, and only then is the route warmed. speed (ADR 0069): the route is warmed again when the
  client reports `finishing` (the speech pause), so the task's first request finds a fresh connection; the
  press's warm is often seconds old by then.
- app `listen{end|cancel}` goes to the client for the active id only.
- the client's `listen_status` / `transcript` come back as `mic` / `heard` for the active id only. Exactly one
  terminal state per id; `listening`, `finishing` and `max_duration` are not terminal. After a stop nothing
  more is forwarded (the tree is ending; the app turns its indicator off when the tree is gone).

While an utterance is open and the client hasn't reported `finishing` (or `max_duration`), `blocks_task()` is
true and the tree refuses a `task` as busy (security review LOW L2, V14): no typed task runs while the mic is
open. A final, which comes after `finishing`, is allowed.

ADR 0088 cloud speech: with a streaming `[stt]` route (`route = "cloud"`) and `bind_cloud(wanted, ...)`, a
press the brain may stream is started with `stream: true` (`streams(utt)`), and both the client's and the
cloud's transcripts for it (`cloud_partial` / `cloud_eager` / `cloud_final` / `cloud_failed`) go through
`hc.app.voice_cloud.CloudMerge`, which keeps one final per id and the final before the terminal.

The transcript is the user's own speech, untrusted: it is passed to the app as it came and never logged here.
The relay holds no task slot: a transcript becomes a task only when the app sends `task`.
"""

import asyncio
import contextlib
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any, Final, Literal

from hc.app import channel
from hc.app.voice_cloud import CloudMerge
from hc.app.voice_messages import TERMINAL, Heard, Mic

VoiceRoute = Literal["on_device", "cloud", "not_on_device", "unavailable"]
ToClient = Callable[[str, str], Awaitable[bool]]
SEEN_MAX: Final = 64


class VoiceRelay:
    def __init__(
        self, *, mic: Callable[[Mic], None], heard: Callable[[Heard], None], route: VoiceRoute,
        stopped: Callable[[], bool], warm: Callable[[str], None],
        span: Callable[[str, float, str], None] | None = None, now_ms: Callable[[], float] | None = None,
    ) -> None:  # fmt: skip
        self._mic, self._heard, self._route = mic, heard, route
        self._stopped, self._warm = stopped, warm
        self._span, self._now_ms = span, now_ms
        self._to_client: ToClient | None = None
        self._client_voice = False
        self.active: str | None = None
        self._app = ""  # the active utterance's app, for the warm at the speech pause
        self._finishing = False
        self._closed: deque[str] = deque(maxlen=SEEN_MAX)
        self._pending: set[asyncio.Task[None]] = set()
        self.merge: CloudMerge | None = None
        self._cloud_wanted: Callable[[], bool] | None = None
        self._cloud_abort: Callable[[str], None] | None = None

    def bind(self, to_client: ToClient, *, client_voice: bool) -> None:
        """Once the client is connected: how to reach it, and whether its hello said it can listen."""
        self._to_client, self._client_voice = to_client, client_voice

    def bind_cloud(self, wanted: Callable[[], bool], *, eager: Callable[[str], None],
                   later: Callable[[float, Callable[[], None]], Any],
                   abort: Callable[[str], None] | None = None) -> None:  # fmt: skip
        """ADR 0088: cloud speech for this tree; `wanted()` is asked at each press (Private mode, route).
        Security pass H1: `abort(utt)` drops a streamed utterance's audio when it ends without a commit."""
        self.merge = CloudMerge(heard=self._heard, close=self._close, end_client=self.end_client, eager=eager,
                                later=later)  # fmt: skip
        self._cloud_wanted, self._cloud_abort = wanted, abort

    def streams(self, utt: str) -> bool:
        """Whether this utterance's `listen{start}` asks the client to stream its audio."""
        return self.merge is not None and self.merge.owns(utt)

    # --- from the app ---------------------------------------------------------------------------------------

    def listen(self, message: channel.Listen) -> None:
        if message.op == "start":
            self._start(message.id, message.app or "")
        elif message.id == self.active and self._to_client is not None and not self._stopped():
            if message.op == "cancel":
                self._abort_cloud(message.id)  # H1: an Esc sends no more of this utterance's audio
            self._track(self._send(message.id, message.op))

    def _start(self, utt: str, app: str) -> None:
        began = self._now_ms() if self._now_ms is not None else 0.0
        reason = self._refusal(utt)
        if reason is not None:
            self._close(utt, "refused", reason)
            self._record("ptt_start", began, "refused")
            return
        self.active, self._finishing, self._app = utt, False, app
        if self.merge is not None and self._cloud_wanted is not None:
            wanted = False
            with contextlib.suppress(Exception):  # a check problem keeps speech on this Mac
                wanted = self._route == "cloud" and self._cloud_wanted()
            if wanted:
                self.merge.start(utt)
        self._track(self._open(utt, app, began))

    def _refusal(self, utt: str) -> str | None:
        if self._stopped():
            return "stopped"
        if self.active is not None or utt in self._closed:
            return "busy"
        if self._route == "not_on_device":
            return "stt_not_on_device"
        if self._route not in ("on_device", "cloud"):
            return "routing_unavailable"
        if self._to_client is None or not self._client_voice:
            return "no_client_voice"
        return None

    async def _open(self, utt: str, app: str, began: float) -> None:
        sent = await self._send(utt, "start")
        self._record("ptt_start", began, "ok" if sent else "error")
        if not sent:
            if self.active == utt:
                self.active = None
                self._close(utt, "stopped", None)
            return
        with contextlib.suppress(Exception):  # a warm problem never touches the utterance
            self._warm(app)

    async def _send(self, utt: str, op: str) -> bool:
        if self._to_client is None:
            return False
        try:
            return await self._to_client(utt, op)
        except Exception:  # the client is gone: the tree is ending
            return False

    # --- from the client ------------------------------------------------------------------------------------

    def client_status(self, utt: str, state: Any, reason: Any, echo: Any = None) -> None:
        if utt != self.active or self._stopped():
            return
        if state in TERMINAL:
            self.active = None
            if state != "finished":
                self._abort_cloud(utt)  # H1: no commit, so none of its audio goes on
            if self.merge is not None and self.merge.client_terminal(utt, state, reason):
                return  # held until the merged final is out
            self._close(utt, state, reason)
        else:
            if state in ("finishing", "max_duration"):
                if self.merge is not None:
                    self.merge.client_finishing(utt)
                if not self._finishing:
                    with contextlib.suppress(Exception):  # a warm problem never touches the utterance
                        self._warm(self._app)
                self._finishing = True
            # ADR 0083: a `listening` carries the mic's echo mode (the app's speaking guard follows it)
            listening = state == "listening"
            speech: Literal["cloud"] | None = "cloud" if listening and self.streams(utt) else None  # ADR 0088
            self._mic(Mic(id=utt, state=state, reason=None, echo=echo if listening else None, speech=speech))

    def blocks_task(self) -> bool:
        """An utterance is open and the client hasn't reported finishing: a `task` now is refused as busy."""
        return self.active is not None and not self._finishing

    def client_transcript(self, utt: str, final: bool, text: str) -> None:
        if utt != self.active or self._stopped():
            return
        began = self._now_ms() if self._now_ms is not None else 0.0
        if self.merge is not None and self.merge.owns(utt):
            self.merge.client_transcript(utt, final, text)
        else:
            self._heard(Heard(id=utt, final=final, text=text))
        if final:
            self._record("ptt_relay", began, "ok")

    # --- from the cloud (ADR 0088; hc.audio.cloud's sink) ---------------------------------------------------

    def cloud_partial(self, utt: str, text: str) -> None:
        if self.merge is not None and not self._stopped():
            self.merge.cloud_partial(utt, text)

    def cloud_eager(self, utt: str, text: str) -> None:
        if self.merge is not None and not self._stopped():
            self.merge.cloud_eager(utt, text)

    def cloud_final(self, utt: str, text: str) -> None:
        if self.merge is not None and not self._stopped():
            self.merge.cloud_final(utt, text)

    def cloud_failed(self, utt: str) -> None:
        if self.merge is not None and not self._stopped():
            self.merge.cloud_failed(utt)

    def _abort_cloud(self, utt: str) -> None:
        if self._cloud_abort is not None and self.streams(utt):
            with contextlib.suppress(Exception):
                self._cloud_abort(utt)
            if self.merge is not None:  # re-check MEDIUM: a later `finished` never waits for it
                with contextlib.suppress(Exception):
                    self.merge.cloud_failed(utt)

    def end_client(self, utt: str) -> None:
        """The cloud ended the turn: end the client's utterance as a second press would."""
        if utt == self.active and self._to_client is not None and not self._stopped():
            self._track(self._send(utt, "end"))

    # --- helpers --------------------------------------------------------------------------------------------

    def _close(self, utt: str, state: Any, reason: Any) -> None:
        """The one terminal `mic` for this id; a second one is dropped."""
        if utt in self._closed:
            return
        self._closed.append(utt)
        self._mic(Mic(id=utt, state=state, reason=reason if state == "refused" else None))

    def _record(self, span: str, began: float, outcome: str) -> None:
        if self._span is None or self._now_ms is None:
            return
        with contextlib.suppress(Exception):  # a timing problem never reaches the relay
            self._span(span, max(0.0, self._now_ms() - began), outcome)

    def _track(self, work: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(work)
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def settle(self) -> None:
        """Wait for in-flight sends (tests, and the tree's end)."""
        while self._pending:
            await asyncio.gather(*list(self._pending), return_exceptions=True)
