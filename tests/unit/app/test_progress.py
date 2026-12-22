"""F180 progress feed (hc.app.progress; contract § 1.2, Rev 2 R1/R3/R4): dispatcher and Session._refuse
records → progress lines + counts; human lines and foreign JSON ignored; labels only from TargetInfo.label,
withheld for secure fields, redacting rules, redacted args, launch and unresolved refs."""

import json
from dataclasses import dataclass
from typing import Any

import pytest

from hc.app.progress import BASE_KEYS, ProgressFeed
from hc.app.task_messages import Progress
from hc.safety.intent import TargetInfo

TID = "tsk_A1b2C3d4E5f6G7h8"


@dataclass
class FakeResolver:
    table: dict[str, TargetInfo]

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.table.get(ref)

    def focused(self) -> TargetInfo | None:
        return None


@dataclass
class FakeSession:
    resolver: FakeResolver


TABLE = {
    "e1": TargetInfo(role="AXButton", label="New Note"),
    "e7": TargetInfo(role="AXTextArea", near="Shopping", value="secret value"),
    "e8": TargetInfo(role="AXButton", label="Send", near="Footer text"),
    "e19": TargetInfo(role="AXTextField", label="Password", secure=True),
    "e20": TargetInfo(role="AXButton", label="‮evil " + "x" * 500),
}


def record(**kw: Any) -> str:
    base: dict[str, Any] = {"event": "planned", "turn": "t", "line_no": 1, "action_id": "a",
                            "decision_id": "d", "agent": "agt_cli", "app": "com.apple.Notes", "verb": "tap",
                            "target": "e1", "args": {}, "outcome": "allow", "would": "allow",
                            "rule_ids": []}  # fmt: skip
    base.update(kw)
    return json.dumps(base)


def feed() -> tuple[ProgressFeed, list[Progress]]:
    sent: list[Progress] = []
    f = ProgressFeed(TID, sent.append)
    f.bind(FakeSession(FakeResolver(TABLE)))
    return f, sent


def test_the_base_key_set_is_the_dispatchers() -> None:
    assert json.loads(record()).keys() == BASE_KEYS


def test_human_lines_and_foreign_json_are_ignored() -> None:
    f, sent = feed()
    for line in ["planned: [cli · Notes] tap e1", "{not json", "[1,2]", '{"event":"planned"}',
                 json.dumps({**json.loads(record()), "extra": 1})]:  # fmt: skip
        f(line)
    assert sent == [] and f.counts.internal == 0 and f.counts.planned == 0


@pytest.mark.parametrize(
    ("would", "kind"),
    [("allow", "would_do"), ("confirm_must", "would_ask"), ("confirm_heads_up", "would_heads_up")],
)
def test_planned_maps_to_its_kind(would: str, kind: str) -> None:
    f, sent = feed()
    f(record(would=would))
    assert sent == [Progress(task=TID, agent="agt_cli", app="com.apple.Notes", step=1, verb="tap", kind=kind,  # type: ignore[arg-type]
                             label="New Note")]  # fmt: skip
    assert f.counts.planned == 1 and f.counts.confirm == (0 if would == "allow" else 1)


def test_denied_counts_and_shows() -> None:
    f, sent = feed()
    f(record(event="denied", would=None, outcome="deny", rule_ids=["label.sends"], target="e8"))
    assert sent[0].kind == "denied" and sent[0].label == "Send" and f.counts.denied == 1


@pytest.mark.parametrize("event", ["held", "ready", "planned-ish"])
def test_held_ready_and_unknown_events_are_internal_never_would_do(event: str) -> None:  # M37
    f, sent = feed()
    f(record(event=event))
    assert sent == [] and f.counts.internal == 1 and f.counts.planned == 0


@pytest.mark.parametrize("would", [None, "maybe"])
def test_planned_without_a_known_would_is_internal(would: str | None) -> None:
    f, sent = feed()
    f(record(would=would))
    assert sent == [] and f.counts.internal == 1


@pytest.mark.parametrize("bad", [{"verb": "post"}, {"agent": "cli"}, {"app": "bad app"}])
def test_unknown_verbs_and_bad_ids_are_internal(bad: dict[str, Any]) -> None:
    f, sent = feed()
    f(record(**bad))
    assert sent == [] and f.counts.internal == 1


def test_the_refuse_record_shape_is_accepted() -> None:  # M30: Session._refuse has no launch_bundle_id
    f, sent = feed()
    f(json.dumps({"event": "denied", "turn": None, "line_no": 2, "action_id": None, "decision_id": None,
                  "agent": "agt_cli", "app": "com.apple.Notes", "verb": "tap", "target": "e1", "args": {},
                  "outcome": "deny", "would": None, "rule_ids": ["session.stopped"]}))  # fmt: skip
    assert len(sent) == 1 and sent[0].kind == "denied" and f.counts.denied == 1


def test_the_launch_record_shape_is_accepted_without_a_label() -> None:
    f, sent = feed()
    f(json.dumps({**json.loads(record(verb="launch", target=None, args={"app": "Safari"})),
                  "launch_bundle_id": "com.apple.Safari"}))  # fmt: skip
    assert sent[0].verb == "launch" and sent[0].label is None and f.counts.planned == 1


def test_a_launch_step_names_the_launched_app_not_the_task_app() -> None:
    """launch-live (human 2026-12-22): "open youtube in chrome" from Cursor showed "Opening Grok Build"."""
    f, sent = feed()
    f(json.dumps({**json.loads(record(verb="launch", target=None, args={"app": "Google Chrome"},
                                      app="com.todesktop.230313mzl4w4u92")),
                  "launch_bundle_id": "com.google.Chrome"}))  # fmt: skip
    assert sent[0].app == "com.google.Chrome"


@pytest.mark.parametrize("bundle", [None, "not a bundle", 7])
def test_a_launch_without_a_good_bundle_keeps_the_task_app(bundle: object) -> None:
    f, sent = feed()
    f(json.dumps({**json.loads(record(verb="launch", target=None, args={"app": "x"})),
                  "launch_bundle_id": bundle}))  # fmt: skip
    assert sent[0].app == "com.apple.Notes"


# --- labels (R4, M32) -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kw", "label"),
    [({"target": "e1"}, "New Note"),
     ({"target": "e7"}, None),  # near-only control: `near` never crosses
     ({"target": "e8"}, "Send"),  # label + near: only the label
     ({"target": "e19"}, None),  # secure field with a label
     ({"target": "e1", "rule_ids": ["deny.secure_field"]}, None),
     ({"target": "e1", "rule_ids": ["always_confirm.credential"]}, None),
     ({"target": "e1", "rule_ids": ["deny.fence_text"]}, None),
     ({"target": "e1", "args": {"text": "<redacted 6 chars>"}}, None),
     ({"target": "e99"}, None),  # unresolved
     ({"target": None}, None)],
)  # fmt: skip
def test_label_rules(kw: dict[str, Any], label: str | None) -> None:
    f, sent = feed()
    f(record(**kw))
    assert sent[0].label == label


def test_hostile_labels_are_escaped_and_capped_at_80_scalars() -> None:
    f, sent = feed()
    f(record(target="e20"))
    shown = sent[0].label
    assert shown is not None and len(shown) <= 80 and "‮" not in shown


def test_typed_text_never_crosses() -> None:  # M16
    f, sent = feed()
    f(record(verb="put", target="e1", args={"text": "TYPED-CANARY"}))
    assert "TYPED-CANARY" not in repr(sent)


def test_a_resolver_that_raises_gives_no_label() -> None:
    class Boom:
        def resolve(self, ref: str) -> TargetInfo | None:
            raise RuntimeError("x")

    sent: list[Progress] = []
    f = ProgressFeed(TID, sent.append)
    f.bind(FakeSession(Boom()))  # type: ignore[arg-type]
    f(record())
    assert sent[0].label is None


# --- which verbs are steps (R1) ---------------------------------------------------------------------------


def test_step_rules() -> None:
    f, sent = feed()
    for verb in ("find", "wait", "look", "say", "done"):
        f(record(verb=verb, target=None))
    assert [p.verb for p in sent] == ["find", "wait", "look", "say"]  # `done` shows nothing
    assert f.counts.planned == 0
    f(record(verb="ask", target=None))
    f(record(verb="fail", target=None))
    assert f.counts.ask == 1 and f.counts.fail == 1 and f.counts.planned == 0
    assert [p.verb for p in sent][-1] == "fail"  # chrome-task: `ask` shows nothing (its question is the end)
    assert [p.step for p in sent] == [1, 2, 3, 4, 5]


def test_steps_stop_at_999_but_counting_goes_on() -> None:
    f, sent = feed()
    for _ in range(1001):
        f(record())
    assert len(sent) == 999 and sent[-1].step == 999 and f.counts.planned == 1001


def test_a_send_that_refuses_is_internal() -> None:
    def refuse(_: Progress) -> None:
        raise ValueError("x")

    f = ProgressFeed(TID, refuse)
    f(record())
    assert f.counts.internal == 1
