"""Cloud and on-device transcripts merged into one `heard` stream per utterance (ADR 0088).

While cloud speech streams an utterance, the client's on-device recognizer keeps running too. For that
utterance, `CloudMerge` decides what the app sees, so the app's pipeline (settle, follow-ups, early start,
echo filter) is unchanged:
- partials: the client's until the cloud has said anything, then the cloud's only (no flicker between two
  recognizers). An `eager` cloud end of turn is a partial plus the early-start hint.
- the final: exactly one per id. The cloud's final wins. A cloud final that arrives while the client is
  still listening asks the client to end the utterance (`end_client`), so the provider's end of turn ends
  it; the client's on-device final then arrives and the cloud text is sent in its place. A client final
  that comes first waits up to `wait_s` for the cloud's, then is sent as it is. A cloud failure sends the
  client's final at once (silent fallback).
- the client's terminal status is held until the final is out, so `heard{final}` still comes before the
  terminal `mic`, as the app expects.
Text is the user's speech, untrusted: passed on, never logged.
"""

import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Final

from hc.app.voice_messages import Heard

__all__ = ["FINAL_WAIT_S", "CloudMerge"]

FINAL_WAIT_S: Final = 1.5
END_WAIT_S: Final = 4.0  # after a cloud final asked the client to end: the longest wait for its final


@dataclass(slots=True)
class _Utterance:
    cloud_seen: bool = False
    cloud_final: str | None = None
    client_final: str | None = None
    failed: bool = False
    finishing: bool = False
    done: bool = False
    terminal: tuple[Any, Any] | None = None
    timer: Any = field(default=None, repr=False)


Later = Callable[[float, Callable[[], None]], Any]


class CloudMerge:
    def __init__(self, *, heard: Callable[[Heard], None], close: Callable[[str, Any, Any], None],
                 end_client: Callable[[str], None], eager: Callable[[str], None], later: Later,
                 wait_s: float = FINAL_WAIT_S) -> None:  # fmt: skip
        self._heard, self._close, self._end_client, self._eager = heard, close, end_client, eager
        self._later, self._wait_s = later, wait_s
        self._utts: dict[str, _Utterance] = {}

    def start(self, utt: str) -> None:
        while len(self._utts) >= 16:  # finished ones are dropped at their terminal; drop the oldest
            self._drop(*next(iter(self._utts.items())))
        self._utts[utt] = _Utterance()

    def owns(self, utt: str) -> bool:
        return utt in self._utts

    # --- from the client ------------------------------------------------------------------------------------

    def client_transcript(self, utt: str, final: bool, text: str) -> None:
        state = self._utts.get(utt)
        if state is None or state.done:
            return
        if not final:
            if not state.cloud_seen or state.failed:
                self._heard(Heard(id=utt, final=False, text=text))
            return
        state.client_final = text
        if state.cloud_final is not None:
            self._emit(utt, state, state.cloud_final)
        elif state.failed:
            self._emit(utt, state, text)
        else:
            self._wait(utt, state, self._wait_s)

    def client_finishing(self, utt: str) -> None:
        state = self._utts.get(utt)
        if state is not None:
            state.finishing = True

    def client_terminal(self, utt: str, state_name: Any, reason: Any) -> bool:
        """True when the terminal is held (the final isn't out yet); it is closed after the final."""
        state = self._utts.get(utt)
        if state is None:
            return False
        if state.done or state.client_final is None:
            self._drop(utt, state)
            return False
        state.terminal = (state_name, reason)
        return True

    # --- from the cloud -------------------------------------------------------------------------------------

    def cloud_partial(self, utt: str, text: str) -> None:
        state = self._utts.get(utt)
        if state is None or state.done or state.failed or not text:
            return
        state.cloud_seen = True
        self._heard(Heard(id=utt, final=False, text=text))

    def cloud_eager(self, utt: str, text: str) -> None:
        state = self._utts.get(utt)
        if state is None or state.done or state.failed or not text:
            return
        self.cloud_partial(utt, text)
        with contextlib.suppress(Exception):  # a hint problem never touches the utterance
            self._eager(text)

    def cloud_final(self, utt: str, text: str) -> None:
        state = self._utts.get(utt)
        if state is None or state.done or state.failed or not text:
            return
        state.cloud_seen = True
        state.cloud_final = text
        self._heard(Heard(id=utt, final=False, text=text))  # the caption shows the final words at once
        if state.client_final is not None:
            self._emit(utt, state, text)
            return
        if not state.finishing:
            with contextlib.suppress(Exception):
                self._end_client(utt)
        self._wait(utt, state, END_WAIT_S)

    def cloud_failed(self, utt: str) -> None:
        state = self._utts.get(utt)
        if state is None or state.done:
            return
        state.failed = True
        if state.client_final is not None:
            self._emit(utt, state, state.client_final)

    # --- helpers --------------------------------------------------------------------------------------------

    def _wait(self, utt: str, state: _Utterance, delay: float) -> None:
        self._cancel(state)

        def fire() -> None:
            state.timer = None
            if state.done:
                return
            text = state.cloud_final if state.cloud_final is not None else state.client_final
            if text is not None:
                self._emit(utt, state, text)

        try:
            state.timer = self._later(delay, fire)
        except RuntimeError:  # no running loop: decide now
            fire()

    def _emit(self, utt: str, state: _Utterance, text: str) -> None:
        if state.done:
            return
        state.done = True
        self._cancel(state)
        self._heard(Heard(id=utt, final=True, text=text))
        if state.terminal is not None:
            name, reason = state.terminal
            self._drop(utt, state)
            self._close(utt, name, reason)

    def _drop(self, utt: str, state: _Utterance) -> None:
        self._cancel(state)
        self._utts.pop(utt, None)

    @staticmethod
    def _cancel(state: _Utterance) -> None:
        if state.timer is not None:
            with contextlib.suppress(Exception):
                state.timer.cancel()
            state.timer = None
