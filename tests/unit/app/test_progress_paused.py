"""vision-p2 (app channel 1.11, ADR 0076): the computer-use loop's yield record becomes one `paused` line;
it is never a counted step, and a malformed one is dropped."""

from hc.app.progress import ProgressFeed
from hc.app.task_messages import Progress, encode_progress
from hc.cu.yield_wait import yield_record

TID = "tsk_A1b2C3d4E5f6G7h8"


def test_a_yield_record_is_one_paused_line() -> None:
    sent: list[Progress] = []
    feed = ProgressFeed(TID, sent.append, live=True)
    feed(yield_record("agt_cli", "com.apple.Safari"))
    (line,) = sent
    assert (line.kind, line.verb, line.label, line.step, line.app) == ("paused", "wait", None, 1,
                                                                       "com.apple.Safari")  # fmt: skip
    assert b'"kind":"paused"' in encode_progress(line)
    assert feed.counts.shown == 0 and feed.counts.planned == 0 and feed.counts.internal == 0


def test_a_malformed_yield_record_is_dropped() -> None:
    sent: list[Progress] = []
    feed = ProgressFeed(TID, sent.append, live=True)
    feed('{"agent":"agt_cli","app":"not a bundle!","event":"yield"}')
    feed('{"agent":"agt_cli","app":"com.apple.Safari","event":"yield","extra":1}')
    assert sent == [] and feed.counts.internal == 0
