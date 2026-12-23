"""vision-core: the computer-use turn (design note § 1), behind `acting = "vision"` (routing.toml [planner]).

`CuTask.turn` has run_once's turn signature, so `run_loop.turns` drives it: stop, the step cap, `done` /
`fail` and every ending work exactly as for the line grammar. One turn:
1. the first turn captures the screen and opens the history (task text, then the fenced AX context, then the
  screenshot); later turns send the last batch's results;
2. the provider's reply: a refusal ends the task (could not); no tool calls is `done` with its sentence;
3. the calls run in order (hc.cu.calls: hit-test -> gate -> ticket -> client); the first failure answers every
  later call with the docs' halt text;
4. after a batch that posted something and didn't end with a screenshot, a fresh capture goes on the last
  result, or `Screen unchanged.` when the frame is the same (no image resent);
5. Rehearsal runs one turn (the actions are gated and printed as planned, nothing is posted). Spend and timing
  go to the steps log (`cu_end`, integers only) and one cost line per task.
"""

import time
from typing import Any

from hc.core.action import Verb
from hc.core.ids import TurnId
from hc.cu import calls
from hc.cu.actions import TOOLSET
from hc.cu.calls import HALT, Runner, State, capture, image_of
from hc.cu.client import CuClient
from hc.cu.cost import Spend
from hc.cu.prompt import SYSTEM, context_block, opening
from hc.observe.table import ElementTable
from hc.providers.base import ProviderError
from hc.providers.computer_use import CuContent, CuResult
from hc.session import run_text as text
from hc.session import task_loop
from hc.session.observe_once import Outcome
from hc.session.stop import stopped_outcome
from hc.session.task_loop import Again, Capped, Finish

CAPTURE_FAILED = "couldn't see the screen (check Screen Recording permission, or Private mode is on)"
PROVIDER_FAILED = "the computer-use model didn't answer; nothing more was done"
PAUSED = "paused: you're using the Mac"


class CuTask:
    def __init__(self, provider: Any) -> None:
        self.provider = provider
        self.history: Any = None
        self.state = State()
        self.pending: tuple[CuResult, ...] = ()
        self.spend = Spend(getattr(provider, "model", ""))

    async def turn(self, session: Any, task: str, io: Any, settings: Any, *, notes: tuple[str, ...] = (),
                   progress: Any = None) -> Any:  # fmt: skip
        del notes  # the line grammar's re-plan notes don't apply: the model sees every result itself
        tag = text.who(session.agent.name, session.target.name)
        client = CuClient(io.send, io.inbox.cu, str(session.agent.id), io.clock, lambda: session.stopped)
        _begin(session)
        if self.history is None:
            shot, _ = await capture(client, self.state)
            if session.stopped:
                return stopped_outcome(session.stop_switch.source)
            if shot is None:
                return Outcome(text.EXIT_TURN, stderr=f"{tag} {CAPTURE_FAILED}")
            self.history = self.provider.new_history(SYSTEM)
            ctx = shot.result.body.context
            content = CuContent(text=opening(task, ctx, session.tag), image=image_of(shot.result))
        else:
            content = CuContent(results=self.pending)
        if session.stopped:
            return stopped_outcome(session.stop_switch.source)
        try:
            reply = await self.provider.step(self.history, content)
        except ProviderError:
            return Outcome(text.EXIT_TURN, stderr=f"{tag} {PROVIDER_FAILED}")
        self.spend.add(reply.usage, reply.model_ms)
        if session.stopped:
            return stopped_outcome(session.stop_switch.source)
        if reply.stop_reason == "refusal":
            return Finish(Verb.FAIL, "The model declined this task.")
        if not reply.calls:
            return Finish(Verb.DONE, reply.text.strip() or None)
        runner = Runner(session, io, client, self.state, TurnId.new(), cap=settings.max_steps,
                        diag=getattr(progress, "diag", None), run=getattr(progress, "run", ""))  # fmt: skip
        results = await self._batch(runner, reply.calls)
        if progress is not None:
            progress.steps = self.state.steps
        if session.stopped or self.state.stopped:
            return stopped_outcome(session.stop_switch.source)
        if self.state.paused:
            return Outcome(text.EXIT_TURN, stderr=f"{tag} {PAUSED}")
        if runner.capped:
            return Capped()
        self.pending = await self._settle(client, session, reply.calls, results, posted=runner.posted)
        if not task_loop.looping(session, settings):
            return Outcome(text.EXIT_OK)
        return Again(ran=len(reply.calls))

    async def _batch(self, runner: Runner, batch: tuple[dict[str, Any], ...]) -> list[CuResult]:
        results: list[CuResult] = []
        failed = False
        for call in batch:
            toolset = TOOLSET if call.get("toolset_name") == TOOLSET else None
            if failed or runner.session.stopped:
                results.append(CuResult(str(call.get("id", "")), toolset, text=HALT, is_error=True))
                continue
            got = await runner.run(call)
            results.append(got)
            failed = got.is_error
        return results

    async def _settle(self, client: CuClient, session: Any, batch: tuple[dict[str, Any], ...],
                      results: list[CuResult], *, posted: int) -> tuple[CuResult, ...]:  # fmt: skip
        """After a batch that posted input, the last result that ran (never a halt answer, whose text is the
        docs' exact sentence) carries a fresh look, or `Screen unchanged.`, and fresh context."""
        ran = [i for i, r in enumerate(results) if r.text != HALT]
        if not posted or not ran or batch[-1].get("name") == "screenshot":
            return tuple(results)
        shot, changed = await capture(client, self.state)
        index = ran[-1]
        last = results[index]
        if shot is None:
            return tuple(results)
        note = context_block(shot.result.body.context, session.tag)
        if not changed:
            note = f"{calls.UNCHANGED}\n{note}"
        body = f"{last.text}\n{note}" if last.text else note
        image = image_of(shot.result) if changed else None
        results[index] = CuResult(last.tool_id, last.toolset, text=body, image=image, is_error=last.is_error)
        return tuple(results)

    def finish(self, session: Any, io: Any, progress: Any) -> None:
        """The task's cost line and the steps log's `cu_end` (integers only)."""
        tag = text.who(session.agent.name, session.target.name)
        if self.spend.turns:
            io.out(f"{tag} {self.spend.line()}")
        log = getattr(progress, "diag", None)
        if log is None:
            return
        counts = {"turns": self.spend.turns, "steps": self.state.steps, "model_ms": self.spend.model_ms,
                  "first_action_ms": self.state.first_action_ms or 0, "in_tokens": self.spend.input_tokens,
                  "cached_tokens": self.spend.cache_read, "cache_write_tokens": self.spend.cache_write,
                  "out_tokens": self.spend.output_tokens, "cost_micro_usd": self.spend.micro_usd(),
                  "task_ms": int((time.monotonic() - self.state.started) * 1000)}  # fmt: skip
        log.cu_end(agent=session.agent.id, run=getattr(progress, "run", ""), counts=counts)


def _begin(session: Any) -> None:
    """The turn's mode (Live only when armed; Session.begin_turn is the one place Live is set). The AX table
    is empty: the computer-use path never acts on element refs."""
    table = ElementTable(gen=0, app_name=session.target.name, window_title=None, has_window=True, reach="ok",
                         capability="ax")  # fmt: skip
    session.begin_turn(table, frozenset(), pid=None, language=None)


async def run(session: Any, task: str, io: Any, settings: Any) -> Any:
    """One task on the computer-use path: `run_loop.turns` over `CuTask.turn`, then its cost line, record."""
    from hc.session import run_loop  # run_loop imports the session package; late, like run_once's turn

    cu = CuTask(settings.cu_provider)
    progress: list[Any] = []

    async def turn(*args: Any, **kwargs: Any) -> Any:
        if kwargs.get("progress") is not None and not progress:
            progress.append(kwargs["progress"])
        return await cu.turn(*args, **kwargs)

    try:
        return await run_loop.turns(session, task, io, settings, turn)
    finally:
        cu.finish(session, io, progress[0] if progress else None)
