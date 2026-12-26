"""Vision-first computer use bodies (protocol v1.15, design note § 13): `screen`, `hit_test`, `input`
(brain -> client, agent-scoped) and their answers. Closed bodies, integers only.

- `screen` asks for one capture of the task's display at the fixed shot size (long edge 1,280 px), with
  handcuffs' own windows, password managers and hard-deny apps excluded; `zoom` captures a region of the last
  shot at a higher resolution; `cursor` reads only the pointer. Read-only, no ticket (like `observe`).
- `hit_test` names what is at a point of a shot (or the focused element, `point: null`): the facts the gate
  reads and the step label shows. Read-only, no ticket.
- `input` is one gated toolset action: ticketed (MAC over the body, hc.safety.tickets kind `input`), bound to
  the Live period, its expiry and the task epoch like `act`. The client maps shot pixels to screen points with
  the shot it names and refuses a point outside it, and refuses a click whose element no longer matches
  `fingerprint` (`stale`).
Screen text (labels, titles, URLs) is untrusted: the brain fences it before any prompt and never logs it.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from hc.wire.common import (
    ActionId,
    AppTarget,
    BundleId,
    Count,
    DecisionId,
    Fingerprint,
    MessageId,
    Pid,
    Point,
    Role,
    SecretHex64,
    TaskSeq,
    Wire,
)
from hc.wire.integration import IntegrationArgs, IntegrationOutcome
from hc.wire.map import MapActArgs, MapOutcome

ShotId = Annotated[str, StringConstraints(pattern=r"^shot_[0-9a-f]{8,32}$")]
Px = Annotated[int, Field(ge=0, le=4095)]
Base64 = StringConstraints(max_length=3_500_000, pattern=r"^[A-Za-z0-9+/=]*$")
Mods = Annotated[str, StringConstraints(pattern=r"^(cmd|ctrl|alt|shift)(\+(cmd|ctrl|alt|shift)){0,3}$")]
Member = Literal["left_click", "right_click", "middle_click", "double_click", "triple_click", "mouse_move",
                 "left_click_drag", "left_mouse_down", "left_mouse_up", "scroll", "type", "key", "hold_key",
                 "launch", "paste", "open_url", "spotlight", "space_left", "space_right", "media",
                 "window", "files", "integration", "map_act"]  # fmt: skip
InputReason = Literal["stopped", "not_armed", "bad_ticket", "expired", "replayed", "replaced", "busy",
                      "private_mode", "wrong_app", "stale", "out_of_range", "secure_field", "user_active",
                      "unsupported", "failed", "gone", "private_window", "not_running", "off_limits",
                      "not_found", "exists", "no_access", "covered", "disabled"]  # fmt: skip
# v1.24: the client's sub-cause of a `stale` refusal (closed values only)
StaleWhy = Literal["front_changed", "app_at_point", "fingerprint_unjudged", "judged_gone_no_twin",
                   "twin_ambiguous", "facts_changed", "site_changed", "not_under", "moved",
                   "focus_changed"]  # fmt: skip
ScreenReason = Literal["private_mode", "denied_app", "no_permission", "failed", "stopped", "private_window"]
HitReason = Literal["stale", "out_of_range", "private_mode", "denied_app", "stopped", "private_window"]
Container = Literal["none", "sheet", "dialog", "popover"]


def _text(n: int) -> StringConstraints:
    return StringConstraints(max_length=n)


class ShotPoint(Wire):
    x: Px
    y: Px


class Region(Wire):
    x0: Px
    y0: Px
    x1: Px
    y1: Px


class ScreenBody(Wire):
    purpose: Literal["turn", "zoom", "cursor"]
    region: Region | None


class ScreenControl(Wire):
    role: Role
    label: Annotated[str, _text(80), Field(repr=False)]
    x: Px
    y: Px


class Focused(Wire):
    role: Role | None
    label: Annotated[Annotated[str, _text(80)] | None, Field(repr=False)]
    secure: bool


class ScreenContext(Wire):
    app: Annotated[Annotated[str, _text(128)] | None, Field(repr=False)]
    bundle_id: BundleId | None
    pid: Pid | None
    window_title: Annotated[Annotated[str, _text(200)] | None, Field(repr=False)]
    url: Annotated[Annotated[str, _text(300)] | None, Field(repr=False)]
    focused: Focused | None
    controls: Annotated[list[ScreenControl], Field(max_length=25, repr=False)]


class Image(Wire):
    media_type: Literal["image/jpeg", "image/png"]
    data: Annotated[str, Base64, Field(repr=False)]


class ScreenDisplay(Wire):
    """v1.29: the captured (main) display's size in global points, so map frames map onto shot pixels."""

    w: Annotated[int, Field(ge=1, le=100000)]
    h: Annotated[int, Field(ge=1, le=100000)]


class ScreenResultBody(Wire):
    reply_to: MessageId
    status: Literal["ok", "refused"]
    reason: ScreenReason | None
    shot_id: ShotId | None
    width: Px
    height: Px
    image: Image | None
    cursor: ShotPoint | None
    context: ScreenContext | None
    display: ScreenDisplay | None  # v1.29: turn shots

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if self.status == "refused":
            if self.reason is None or self.shot_id is not None or self.image is not None:
                raise ValueError("refused: a reason, no shot")
        elif self.reason is not None or self.shot_id is None:
            raise ValueError("ok: a shot id, no reason")
        return self


class HitTestBody(Wire):
    shot_id: ShotId
    point: ShotPoint | None  # None: the focused element


class HitFacts(Wire):
    role: Role | None
    subrole: Role | None
    label: Annotated[Annotated[str, _text(80)] | None, Field(repr=False)]
    near: Annotated[Annotated[str, _text(80)] | None, Field(repr=False)]  # the nearest named ancestor's label
    value: Annotated[Annotated[str, _text(80)] | None, Field(repr=False)]  # never for a secure element
    secure: bool
    in_web: bool | None
    # v1.16 (ADR 0076): the Return structure facts ADR 0072 reads (hc.safety.search_return), from the same
    # ancestor walk as `in_web`; None is unknown and never qualifies a search.
    container: Container | None
    in_search: bool | None
    in_toolbar: bool | None
    autocomplete: bool | None
    default_button: bool | None  # the element's window has a default button (Return fires it first)
    bundle_id: BundleId | None
    pid: Pid | None
    fingerprint: Fingerprint | None
    # v1.19 (v0.2): the host of the web page holding the element (its AXWebArea's AXURL); None outside web
    # content or unread. Kept for later use; ADR 0081: nothing in the gate keys on a site.
    site: Annotated[str, StringConstraints(pattern=r"^[a-z0-9.-]{1,253}$")] | None


class HitResultBody(Wire):
    reply_to: MessageId
    status: Literal["ok", "none", "refused"]
    reason: HitReason | None
    facts: HitFacts | None
    screen: Point | None  # the mapped global screen point (for the overlay cursor)

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if (self.status == "refused") != (self.reason is not None):
            raise ValueError("a reason iff refused")
        if self.status == "refused" and self.facts is not None:
            raise ValueError("refused: no facts")
        return self


FilePath = Annotated[str, StringConstraints(min_length=1, max_length=1024, pattern=r"^[^\x00-\x1f\x7f]+$")]
FileName = Annotated[str, StringConstraints(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f\x7f/:]+$")]
FileOp = Literal[
    "stat", "list", "reveal", "open", "new_folder", "move", "rename", "zip", "trash", "screenshot", "put_back"
]  # v1.33 (fix-actions): put_back, an undo's way out of the user's Trash
FileCount = Annotated[int, Field(ge=0, le=100)]
Minute = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$")]


FileId = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,20}:[0-9]{1,20}$")]


class FileStatItem(Wire):
    """Security pass 2026-12-24 (ADR 0079): one item as the client resolved it: its real path (a symbolic
    link's own place, never its target, for trash / move / rename), display name, kind, how many items a
    folder holds (nested, capped at 10,000) and its device:inode. Bound into `judged`, re-checked at post."""

    path: Annotated[FilePath, Field(repr=False)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=255), Field(repr=False)]
    kind: Literal["folder", "file", "app", "alias", "link", "other"]
    inside: Annotated[int, Field(ge=0, le=10000)] | None
    id: FileId


class FileJudged(Wire):
    """v1.18 (ADR 0079): the stat facts the gate judged; the client re-reads them and refuses `stale`."""

    count: FileCount
    overwrite: bool
    runnable: bool
    items: Annotated[list[FileStatItem], Field(max_length=100, repr=False)]


class FileArgs(Wire):
    op: FileOp
    paths: Annotated[list[FilePath], Field(min_length=1, max_length=100, repr=False)]
    dest: Annotated[FilePath | None, Field(repr=False)]
    name: Annotated[FileName | None, Field(repr=False)]
    window: Literal["front", "screen"] | None
    judged: FileJudged | None
    purpose: Literal["open", "move", "rename", "trash"] | None  # a stat's: the operation it checks for


class FileFacts(Wire):
    count: FileCount  # how many of the paths exist
    folder: Annotated[Annotated[str, _text(80)] | None, Field(repr=False)]  # their folder's display name
    overwrite: bool  # a move / rename destination already exists
    runnable: bool  # an app bundle, installer, disk image, script or executable
    items: Annotated[list[FileStatItem], Field(max_length=100, repr=False)]


class FileItem(Wire):
    name: Annotated[str, StringConstraints(min_length=1, max_length=255), Field(repr=False)]
    kind: Literal["folder", "file", "app", "alias", "other"]
    bytes: Annotated[int, Field(ge=0, le=9007199254740991)] | None
    modified: Minute | None
    added: Minute | None


class FileMove(Wire):
    """One undo record: src -> dst (src None: created; dst the Trash location for a trash)."""

    src: Annotated[FilePath | None, Field(repr=False)]
    dst: Annotated[FilePath | None, Field(repr=False)]


class FileOutcome(Wire):
    facts: FileFacts | None  # stat
    items: Annotated[
        Annotated[list[FileItem], Field(max_length=200)] | None, Field(repr=False)
    ]  # newest first
    more: Annotated[int, Field(ge=0, le=1000000)] | None  # list: items past the cap
    undo: Annotated[Annotated[list[FileMove], Field(max_length=100)] | None, Field(repr=False)]


class InputArgs(Wire):
    point: ShotPoint | None
    to: ShotPoint | None
    text: Annotated[Annotated[str, _text(4000)] | None, Field(repr=False)]
    direction: Literal["up", "down", "left", "right"] | None
    amount: Annotated[int, Field(ge=1, le=15)] | None
    repeat: Annotated[int, Field(ge=1, le=20)] | None
    duration_ms: Annotated[int, Field(ge=0, le=10000)] | None
    mods: Mods | None
    files: FileArgs | None  # v1.18 (ADR 0079): member `files` only
    integration: IntegrationArgs | None  # v1.22 (ADR 0085): member `integration` only
    map: MapActArgs | None  # v1.25 (live map): member `map_act` only


class InputBody(Wire):
    action_id: ActionId
    decision_id: DecisionId
    ticket: SecretHex64
    arm_id: MessageId
    expires_ns: Count
    task_seq: TaskSeq
    shot_id: ShotId
    member: Member
    args: InputArgs
    app: AppTarget
    fingerprint: Fingerprint | None


class InputResultBody(Wire):
    action_id: ActionId
    status: Literal["done", "failed", "refused"]
    reason: InputReason | None
    stale_why: StaleWhy | None  # v1.24: why a `stale` refusal was stale (null otherwise or unknown)
    ms: Annotated[int, Field(ge=0, le=600000)] | None
    files: FileOutcome | None  # v1.18 (ADR 0079): a `files` step's answer
    integration: IntegrationOutcome | None  # v1.22 (ADR 0085): an `integration` step's answer
    map: MapOutcome | None  # v1.25: a `map_act` step's judged effect (null otherwise or when not acted)
    # v1.20 (ADR 0082): whether the front window's accessibility snapshot changed after a done pointer or key
    # step (null: unknown, not measured, or not done)
    changed: bool | None

    @model_validator(mode="after")
    def _rules(self) -> Self:
        if (self.status == "done") != (self.reason is None):
            raise ValueError("a reason iff not done")
        return self
