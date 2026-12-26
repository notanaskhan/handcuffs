"""Release 2 item 1 (engine plan § 5, general agent § 6 "run planned steps back to back"): streamed plans.

The planner's reply is read as a stream (a provider with `streams` and `stream`, hc.providers.anthropic_cu);
each tool call starts the moment its JSON is complete, through the same `Runner.run` (hit-test -> gate ->
ticket -> client) as a whole batch, while the model is still writing the next calls. The batch rules are
the whole-reply ones (hc.cu.loop `_batch`), applied as calls land:

- the first failure (an error, a refusal, a denial, a pause, a stop, the cap) answers every later call with
  the docs' halt text; so does a step that changed nothing (`noEffect`, state.unchanged): later steps were
  planned without seeing it, so the model looks first;
- a `task_done` is held until the next call arrives (then it wasn't last: refused, the rest halts) or the
  reply ends (the trailing `task_done` the loop judges);
- an `ask_user` as the first call is held to the end: alone, it is the loop's question (nothing ran);
  followed by anything, it is refused like a whole batch's and the rest halts;
- the asked read (hc.session.heard) is awaited before the first step, as before a whole batch.

Reading runs in its own task so the model's time is measured apart from the steps', and a stop cancels it
at once (the task then ends). A refusal stop reason arrives last: steps that already ran stay (they went
through the gate like any step); the loop then ends the task as declined.
"""

import asyncio
import contextlib
import time
from dataclasses import dataclass
from typing import Any

from hc.cu import ask, finish
from hc.cu.actions import TOOLSET
from hc.cu.calls import HALT, Runner
from hc.cu.prompt import withhold
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuContent, CuResult, CuTurn
from hc.session import heard

POLL_S = 0.05
BROKEN = "the computer-use stream broke"


@dataclass
class Streamed:
    reply: CuTurn
    results: list[CuResult]  # one per call of the batch (the calls but a trailing task_done)
    first_call_ms: int  # model call -> the first call's JSON complete (0: no call)
    first_step_ms: int  # model call -> the first step started (0: none started)


def streams(provider: Any) -> bool:
    return getattr(provider, "streams", False) is True and callable(getattr(provider, "step_stream", None))


async def run(provider: Any, history: Any, content: CuContent, runner: Runner) -> Streamed | None:
    """The reply with its batch already run; None when the user stopped meanwhile. A provider failure is
    raised as a fresh ProviderError (the loop's PROVIDER_FAILED), after the steps that already ran."""
    began = time.monotonic()
    queue: asyncio.Queue[Any] = asyncio.Queue()
    content = withhold(content)  # plan.md § 9 (the loop withholds already; kept for any other caller)
    pump = asyncio.create_task(_pump(provider.step_stream(history, content), queue))
    batch = _Batch(runner, began)
    try:
        while True:
            item = await _next(queue, runner)
            if item is None:
                return None
            if isinstance(item, ProviderError):
                raise ProviderError(str(item)) from None
            if isinstance(item, CuTurn):
                await batch.end()
                first_call = int(item.first_call_ms) if item.calls else 0
                return Streamed(item, batch.results, first_call, batch.first_step_ms)
            await batch.land(item)
    finally:
        if not pump.done():
            pump.cancel()
        with contextlib.suppress(BaseException):
            await pump


async def _pump(items: Any, queue: asyncio.Queue[Any]) -> None:
    try:
        async for item in items:
            queue.put_nowait(item)
    except ProviderError as err:
        queue.put_nowait(err)
    except Exception:  # never leave the loop waiting on a reader that died
        queue.put_nowait(ProviderError(BROKEN))
    finally:
        with contextlib.suppress(Exception):
            await items.aclose()


async def _next(queue: asyncio.Queue[Any], runner: Runner) -> Any:
    """The next streamed item; None as soon as the user stops."""
    while True:
        if runner.session.stopped or runner.state.stopped:
            return None
        try:
            return await asyncio.wait_for(queue.get(), POLL_S)
        except TimeoutError:
            continue


class _Batch:
    def __init__(self, runner: Runner, began: float) -> None:
        self.runner, self.began = runner, began
        self.results: list[CuResult] = []
        self.first_step_ms = 0
        self._failed = False
        self._seen = 0
        self._done: dict[str, Any] | None = None  # a task_done not yet known to be last
        self._ask: dict[str, Any] | None = None  # an ask_user that came first
        self._asked = False

    async def land(self, call: dict[str, Any]) -> None:
        self._seen += 1
        if self._done is not None:  # it wasn't the last call
            self._answer(finish.refused(self._done, finish.NOT_LAST))
            self._done = None
        if self._ask is not None:  # not alone
            self._answer(ask.refused(self._ask))
            self._ask = None
        if finish.is_finish(call):
            self._done = call
        elif ask.is_ask(call) and self._seen == 1:
            self._ask = call
        else:
            await self._run(call)

    async def end(self) -> None:
        if not self._asked:
            await heard.ready(self.runner.session)  # ADR 0081: as before a whole batch
        if self._ask is not None:  # alone: the loop asks (nothing ran); answered in case it doesn't
            self._answer(ask.refused(self._ask))

    def _answer(self, got: CuResult) -> None:
        self.results.append(got)
        self._failed = self._failed or got.is_error

    async def _run(self, call: dict[str, Any]) -> None:
        runner = self.runner
        toolset = TOOLSET if call.get("toolset_name") == TOOLSET else None
        if self._failed or runner.session.stopped:
            self.results.append(CuResult(str(call.get("id", "")), toolset, text=HALT, is_error=True))
            return
        if ask.is_ask(call):
            self._answer(ask.refused(call))
            return
        if not self._asked:
            self._asked = True
            await heard.ready(runner.session)
        if not self.first_step_ms:
            self.first_step_ms = max(1, int((time.monotonic() - self.began) * 1000))
        posted = runner.posted
        got = await runner.run(call)
        self._answer(got)
        if runner.posted > posted and runner.state.unchanged is not None:  # noEffect: look before more
            self._failed = True
