"""Action bodies: act, its result, bring-forward and bring-back (plan.md sections 3, 4.3, 5.1, 5.2).
F062 (v1.8): `act_result.range`, the proven span of an insert."""

from typing import Annotated, Literal, Self, get_args

from pydantic import Field, StringConstraints, model_validator

from hc.wire.common import (
    ActionId,
    AppTarget,
    AxError,
    BundleId,
    Combo,
    Count,
    DecisionId,
    ElementRef,
    FailureReason,
    Fingerprint,
    Label,
    MessageId,
    RefusalReason,
    SecretHex64,
    TaskSeq,
    Wire,
)

TargetText = Annotated[str, StringConstraints(max_length=2000)]
Utf16Offset = Annotated[int, Field(ge=0, le=2147483647)]


class Press(Wire):
    op: Literal["press"]


class Insert(Wire):
    op: Literal["insert"]
    text: TargetText
    at: Literal["end", "start", "selection"]


class ReplaceRange(Wire):
    """Replace `length` UTF-16 units at `location` (undo restores old text this way, plan 4.5). F063 (v1.11):
    only if those units are exactly `expect`'s; otherwise the client refuses `stale` and writes nothing."""

    op: Literal["replace_range"]
    text: TargetText
    location: Utf16Offset
    length: Utf16Offset
    expect: TargetText  # F063 v1.11: the client writes only if the field holds exactly this at the range


class SetText(Wire):
    """Whole-value set: plain single-line fields only."""

    op: Literal["set"]
    text: Annotated[str, StringConstraints(max_length=2000, pattern=r"^[^\n]*$")]


class Keys(Wire):
    op: Literal["keys"]
    combo: Combo


class Scroll(Wire):
    op: Literal["scroll"]
    direction: Literal["up", "down", "left", "right"]
    amount: Annotated[int, Field(ge=1, le=50)]


class Pick(Wire):
    op: Literal["pick"]
    item: Label


class Launch(Wire):
    op: Literal["launch"]
    bundle_id: BundleId


Args = Annotated[
    Press | Insert | ReplaceRange | SetText | Keys | Scroll | Pick | Launch, Field(discriminator="op")
]
TARGETED_OPS = frozenset({"press", "insert", "replace_range", "set", "pick"})


class Target(Wire):
    ref: ElementRef
    fingerprint: Fingerprint


class ActBody(Wire):
    action_id: ActionId
    decision_id: DecisionId
    ticket: SecretHex64
    live: bool
    arm_id: MessageId  # F049: the `arm` this ticket belongs to (one Live period)
    expires_ns: Count  # F049: mach uptime ns (plan § 3 ts_ns domain); the client refuses after it
    app: AppTarget
    gen: Count
    target: Target | None
    focus_fp: Fingerprint | None  # F049: the focused row the gate judged (keys/insert); checked per key
    task_seq: TaskSeq  # F185 v1.9: the task epoch; the client refuses it after a task_cancel (MAC-covered)
    args: Args

    @model_validator(mode="after")
    def _target_rules(self) -> Self:
        if self.args.op != "launch" and self.app.pid is None:
            raise ValueError("pid is required unless launching")
        if self.args.op in TARGETED_OPS and self.target is None:
            raise ValueError(f"op {self.args.op} needs a target")
        return self


class TextRange(Wire):
    """F062 (v1.8, ADR 0048): where an insert's text landed, in UTF-16 units, proven by the client's read-back
    and caret read right after the write. Numbers only; never text from the app."""

    location: Utf16Offset
    length: Utf16Offset


# pointer-click (v1.13, ADR 0071): which rung of a tap's click ladder acted (closed; never text).
ClickVia = Literal["press", "ancestor_press", "select", "show_menu", "pick", "focus", "pointer"]


class ActResultBody(Wire):
    action_id: ActionId
    status: Literal["verified", "failed", "unverifiable", "refused"]
    reason: RefusalReason | FailureReason | None
    ax_error: AxError | None
    readback: Label | None
    act_us: Count | None
    verify_us: Count | None
    range: TextRange | None  # F062 (v1.8): only with `verified`
    via: ClickVia | None  # pointer-click (v1.13, ADR 0071): the rung that acted; never on refused

    @model_validator(mode="after")
    def _status_rules(self) -> Self:
        if self.status in ("verified", "unverifiable") and self.reason is not None:
            raise ValueError(f"{self.status} carries no reason")
        if self.status == "refused":
            if self.reason not in get_args(RefusalReason):
                raise ValueError("refused needs a refusal reason")
            if self.act_us is not None or self.verify_us is not None:
                raise ValueError("refused actions have no timings")
            if self.via is not None:
                raise ValueError("refused actions name no click rung")
        if self.status == "failed" and self.reason not in get_args(FailureReason):
            raise ValueError("failed needs a failure reason")
        if self.range is not None and self.status != "verified":
            raise ValueError("only a verified result carries a range")
        return self


class BringForwardBody(Wire):
    action_id: ActionId
    decision_id: DecisionId
    ticket: SecretHex64
    arm_id: MessageId
    expires_ns: Count
    app: AppTarget
    wait_ms: Annotated[int, Field(ge=1, le=2000)]
    hold: bool  # F053 v1.5: keep the target in front until `bring_back` (ADR 0037); covered by the MAC
    task_seq: TaskSeq  # F185 v1.9 (ADR 0051)


class BringForwardDoneBody(Wire):
    action_id: ActionId
    status: Literal["ok", "timeout", "refused", "failed"]
    reason: RefusalReason | None
    home_bundle_id: BundleId | None
    reach_us: Count | None
    return_us: Count | None

    @model_validator(mode="after")
    def _reason_only_when_refused(self) -> Self:
        if (self.status == "refused") != (self.reason is not None):
            raise ValueError("reason is required when refused and only then")
        return self


class BringBackBody(Wire):
    """F053 v1.5 (ADR 0037): end the hold of this action's bring-forward; no ticket, no bundle id."""

    action_id: ActionId


BringBackReason = Literal["user_moved", "secure_input", "home_gone", "unknown_front"]


class BringBackDoneBody(Wire):
    """`reason` is set iff `left_alone`; `return_us` iff `restored`. Never a bundle id."""

    action_id: ActionId
    status: Literal["restored", "left_alone", "none"]
    reason: BringBackReason | None
    return_us: Count | None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if (self.status == "left_alone") != (self.reason is not None):
            raise ValueError("reason is required when left_alone and only then")
        if (self.status == "restored") != (self.return_us is not None):
            raise ValueError("return_us is required when restored and only then")
        return self


class TaskCancelBody(Wire):
    """F185 v1.9 (ADR 0051): cancel one task of this agent; acts and bring-forwards with `task_seq` <= this
    are refused from now on. No ticket: it only stops and releases."""

    task_seq: TaskSeq


class TaskCancelledBody(Wire):
    """The client's answer after the agent's held input was released and its hold ended. Counts and a closed
    enum only."""

    task_seq: TaskSeq
    released: Annotated[int, Field(ge=0, le=1024)]
    failed: Annotated[int, Field(ge=0, le=1024)]
    hold: Literal["restored", "left_alone", "none"]
