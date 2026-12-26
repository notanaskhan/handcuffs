"""fix-actions (app channel 1.17): a `files` or `integration` step that went through is a step like any input,
shown with its own verb and no label, and the task ends done. Before 1.17 the feed had no app verb for either
and counted each one `internal`: every file task ended "something went wrong inside handcuffs"."""

import pytest

from hc.app.progress import ProgressFeed
from hc.app.result import classify
from hc.app.task_messages import Progress, encode_progress
from unit.app.test_progress import TABLE, TID, FakeResolver, FakeSession, record
from unit.app.test_progress_live import result_record


@pytest.mark.parametrize("verb", ["file", "integration"])
def test_a_done_file_or_integration_step_ends_done(verb: str) -> None:
    sent: list[Progress] = []
    f = ProgressFeed(TID, sent.append, live=True)
    f.bind(FakeSession(FakeResolver(TABLE)))
    args = {"files": "<redacted 40>"} if verb == "file" else {}
    for n in (1, 2):
        f(record(event="acting", action_id=f"a{n}", would=None, verb=verb, target=None,
                 app="com.google.Chrome", args=args))  # fmt: skip
        f(result_record("verified", f"a{n}"))
    assert [(p.verb, p.kind, p.label) for p in sent] == [(verb, "acting", None)] * 2
    assert f.counts.internal == 0 and f.counts.planned == 2
    assert classify("turn", 0, f.counts, None) == ("done", None)
    encode_progress(sent[0])  # the wire accepts the verb
