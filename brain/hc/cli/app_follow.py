"""task-stream (human 2026-12-24; app channel 1.12): `task{follows}` in an `hc session` tree's task slot.

The app sends speech from the same listening stretch as a task that `follows` the task it saw running. In
`AppTasks.accept`, before the replace rules:
- `follows` is the current task (queued or running, not being replaced): its text joins that task's
  `FollowUps` (hc.session.follow_ups); the vision loop takes it at the next turn boundary. No result now: the
  id gets the current task's own result, sent just before it (exactly one result per accepted id).
- `follows` is the task waiting as `next` (a replacement not started yet): its text is added to that task's
  text and its id shares that task's result.
- `follows` is the task that ended last, within CARRY_WINDOW_NS, and nothing runs: it starts as a new task
  whose text carries the previous task and its final sentence as context.
- Anything else: an ordinary task (the replace rules apply, as for any submit).
When a task's run returns with follow-ups nobody took (the line-grammar path, Rehearsal, or speech that came
just as it ended), they start as one new task carrying it (`left_over`), unless it was replaced or stopped.

Follow-up text is the user's speech, checked like any task text (`check_task` and something printable) before
it joins; every action it leads to goes through the same gate. Nothing here acts.
"""

from dataclasses import dataclass, field
from dataclasses import replace as with_fields

from hc.app import channel
from hc.session.follow_ups import ADDED, CARRY_WINDOW_NS, FollowUps, carry


@dataclass
class Ended:
    """The task that ended last: what a follow-up just after it carries."""

    id: str
    text: str
    summary: str | None
    at_ns: int


@dataclass
class Slot:
    """The follow-up state of the current task and of the one waiting as `next`."""

    current: FollowUps | None = None
    text: str = ""  # the current task's own text
    next_joined: list[str] = field(default_factory=list)  # ids merged into `next`: they share its result
    ended: Ended | None = None

    def begin(self, task: channel.Task, joined: list[str] | None = None) -> None:
        self.current, self.text = FollowUps(), task.text
        self.current.joined.extend(joined or [])

    def join_next(self, waiting: channel.Task, task: channel.Task) -> channel.Task | None:
        """`task`'s text added to the waiting task's; None when the whole would be too long."""
        text = f"{waiting.text}\n{ADDED}{task.text}"
        if len(text) > channel.TASK_TEXT_MAX:
            return None
        self.next_joined.append(task.id)
        return with_fields(waiting, text=text)

    def carried(self, task: channel.Task, now_ns: int) -> channel.Task:
        """A follow-up of the task that just ended: a new task carrying it, or `task` unchanged."""
        last = self.ended
        if last is None or task.follows != last.id or now_ns - last.at_ns > CARRY_WINDOW_NS:
            return task
        return with_fields(task, text=carry([task.text], last.text, last.summary), follows=None)

    def instead(self, task: channel.Task) -> channel.Task:
        """Release 2: "instead ..." while the current task runs: a replacement carrying the current task's
        text as context (no `follows`, so the replace rules apply)."""
        return with_fields(task, text=carry([task.text], self.text, None), follows=None)

    def finished(self, task_id: str, now_ns: int) -> list[str]:
        """The current task's result is due: the follow-up ids that share it (closing its queue)."""
        follow, self.current = self.current, None
        if follow is None:
            return []
        shared = follow.joined + [left_id for left_id, _ in follow.close()]
        self.ended = Ended(task_id, self.text, follow.summary, now_ns)
        return shared

    def left_over(self, task: channel.Task) -> channel.Task | None:
        """After a normal end: the follow-ups nobody took, as one new task carrying this one (its id is the
        last follow-up's; the others share its result)."""
        follow = self.current
        if follow is None:
            return None
        left = follow.close()
        if not left:
            return None
        texts = [text for _, text in left]
        new = channel.Task(id=left[-1][0], text=carry(texts, task.text, follow.summary), app=task.app)
        self.next_joined = [left_id for left_id, _ in left[:-1]]
        return new
