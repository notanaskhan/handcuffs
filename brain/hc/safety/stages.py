"""Gate stages that exist so far. Order and owners: hard-deny (F018), fence text (F047), permission labels
(F040), scope / allowed apps (F041), private mode (F042), focus change (F053), always-confirm (F038, this
file; F137 adds the grant class from hc.safety.grant), risk (F045), name floor (F039), and last the
decisions-model part of the risk check (F092), which runs only after a card (F187). default_stages() grows
with them.

Autonomy (human 2026-12-22, ADR 0067): delete (incl. `keys:unplaced`), quit and a tap into a long note or
document in a normal window (hc.safety.long_text) just run with `note:<rule id>` while
`rules/confirm.toml` `[asks]` says false; send, spend, grant and the other unreadable facts still ask.

Always-confirm since F187 (spec S-4, S-4a, ADR 0055): only the one-tap classes ask (spend, delete incl.
`keys:unplaced`, send, quit, grant, and the facts the gate couldn't read as `name_floor.unknown` /
`name_floor.oversized`). Line breaks outside the allowlist, non-English UIs, uncertain classifications and
search Returns just run: allow with a `note:<rule id>` reason, never a card. F195 (L37): the close class (a
tab or window close: cmd+w, cmd+shift+w, cmd+alt+w, a window's close button, Close menu items) just runs
with `note:always_confirm.close`; quit keeps `always_confirm.quit`. Credential entry is hard-deny's.

F188 (ADR 0055 § 3): a press of a control showing money (hc.safety.spend.check: tap, pick, space or Return on
a non-editable focus, put into a non-editable target) adds `always_confirm.spend` (+ `money:press`) in every
UI language and label profile; spend's own failed read adds `name_floor.unknown` (+ `money:unreadable`).
F188 security fix H1 (human decision 2026-12-21): a press of a control named by a send word in any language
or a send icon (hc.safety.send.check, same paths) adds `always_confirm.send` (+ `send:press`) in every UI
language and label profile; the send flip below treats it like every other send tap.
"""

import re
from typing import Any

from hc.core.action import Action, IntentClass, Verb
from hc.safety import asked_gate, confirm_rules, grant, send, spend
from hc.safety.confirm_rules import SEND_RULE, ConfirmRules, line_break_runs
from hc.safety.gate import NOTE, REASON, GateContext, Outcome, StageResult
from hc.safety.hard_deny import CREDENTIAL as DENY_CREDENTIAL
from hc.safety.hard_deny import vision_pointer, vision_typing
from hc.safety.intent import (
    LINE_BREAKS,
    MODIFIERS,
    PRESS_KEYS,
    TYPE_KEYS,
    TargetInfo,
    classify,
    lookup,
    normalise_combo,
)
from hc.safety.long_text import long_text_tap
from hc.safety.policy import Situation, decide, kinds_of
from hc.safety.policy_facts import permission
from hc.safety.return_model import model_decides, money_return, structural_floor
from hc.safety.search_return import OMNIBOX_RETURN, SEARCH_KINDS

IC = IntentClass
SPEND, DELETE, QUIT = "always_confirm.spend", "always_confirm.delete", "always_confirm.quit"
CARD_RULES = {IC.SEND: SEND_RULE, IC.DELETE: DELETE, IC.QUIT: QUIT, IC.SPEND: SPEND}
ALWAYS_CONFIRM_RULES = frozenset({*CARD_RULES.values(), grant.GRANT_RULE})  # the one-tap set (S-4)
NEWLINE, UNCERTAIN = "always_confirm.newline", "always_confirm.uncertain"
NON_ENGLISH_UI, NON_ENGLISH_FIELD = "always_confirm.non_english_ui", "always_confirm.non_english_field"
CLOSE = "always_confirm.close"  # F195 (L37): closing a tab or window just runs; quit keeps its tap
NOTE_RULES = frozenset(
    {NEWLINE, UNCERTAIN, NON_ENGLISH_UI, NON_ENGLISH_FIELD, CLOSE, asked_gate.NOTE_RULE}
)  # just runs, a note (Phase A, ADR 0081: a send the user's own words asked for)
FLOOR_UNKNOWN, FLOOR_OVERSIZED = "name_floor.unknown", "name_floor.oversized"
UNREADABLE = frozenset(
    {"unknown-target", "resolver-error", "unknown-verb"}
)  # H1: facts the gate couldn't read
OVERSIZED = frozenset({"oversized-field", "oversized-text", "keys:oversized"})
UNPLACED = ("keys:function:", "keys:unlisted:", "keys:shortcut:")  # M1: app shortcuts can delete
UNPLACED_REASON = "keys:unplaced"
# Security pass 2026-12-22 (ADR 0067): ctrl+m (CR), ctrl+j (LF) and ctrl+o (accept-line) run the typed line
# in a terminal like Return; typed control characters other than tab can too. Both are one send tap
# everywhere.
CONTROL_RETURNS = frozenset({"m", "j", "o"})
CONTROL_SEND_REASON, CONTROL_TEXT_REASON = "keys:send:control", "put:control"
_ENGLISH = re.compile(r"en(?:[-_][a-z0-9]{2,8})*", re.IGNORECASE)


def is_english(language: str | None) -> bool:
    """en, en-GB, en_US, EN-us. Unknown (None, "", malformed) is not English: the gate fails closed."""
    return isinstance(language, str) and _ENGLISH.fullmatch(language) is not None


def _non_english_rule(action: Action, reasons: tuple[str, ...]) -> str | None:
    """Which note a non-English UI gets (the English word sets can't read it; ADR 0055 L25: just runs)."""
    if action.verb in (Verb.TAP, Verb.PICK) or any(r.startswith(PRESS_KEYS) for r in reasons):
        return NON_ENGLISH_UI
    typing = action.verb is Verb.PUT or any(r.startswith(TYPE_KEYS) for r in reasons)
    if typing or not SEARCH_KINDS.isdisjoint(reasons):
        return NON_ENGLISH_FIELD
    return None  # OMNIBOX_RETURN: its pin holds the browser's English label


def _unplaced(action: Action, intent: IntentClass, needs: bool, reasons: tuple[str, ...]) -> bool:
    """A key combo the classifier can't place (a function key, an unlisted combo, a plain key or a paste with
    no editable focus): delete family, one tap (M1)."""
    if action.verb is not Verb.KEYS or not needs or "resolver-error" in reasons:
        return False
    if any(r.startswith(UNPLACED) for r in reasons):
        return True
    return intent is IC.TYPE and all(r.startswith(TYPE_KEYS) for r in reasons)  # paste, focus not editable


def _control_return(action: Action) -> bool:
    """keys ctrl+m / ctrl+j / ctrl+o (any other modifiers but cmd): a Return in a terminal."""
    if action.verb is not Verb.KEYS:
        return False
    combo = action.args.get("combo")
    pressed = normalise_combo(combo) if isinstance(combo, str) and len(combo) <= 200 else None
    if pressed is None or "ctrl" not in pressed or "cmd" in pressed:
        return False
    main = pressed - MODIFIERS
    return len(main) == 1 and main <= CONTROL_RETURNS


def _has_control(action: Action) -> bool:
    """Typed text holding a C0 control character (but tab and the line breaks) or DEL: a terminal may run
    it."""
    if action.verb is not Verb.PUT:
        return False
    text = str(action.args.get("text", ""))
    return any((c < " " or c == "\x7f") and c != "\t" and c not in LINE_BREAKS for c in text)


def _target(action: Action, ctx: GateContext) -> TargetInfo | None:
    ref = action.target
    if not isinstance(ref, str) or not ref:
        return None
    target, ok = lookup(ctx.resolver, "resolve", ref)
    return target if ok else None


class AlwaysConfirmStage:
    """Classifies the action itself (never trusts Action.intent); asks only for the one-tap classes."""

    name = "always_confirm"

    def __init__(self, rules: ConfirmRules | None = None) -> None:
        self.rules = rules if rules is not None else confirm_rules.default_rules()
        if type(self.rules) is not ConfirmRules:
            raise TypeError("AlwaysConfirmStage needs ConfirmRules")

    def __call__(self, action: Action, ctx: GateContext) -> StageResult:
        result = classify(action, ctx.resolver)
        raw = tuple(result.reasons)
        reasons = tuple(r for r in raw if REASON.fullmatch(r))
        if result.intent is IC.CREDENTIAL:  # hard-deny's rule (S-3); denied here too, defence in depth
            return StageResult(Outcome.DENY, (DENY_CREDENTIAL,), reasons)
        cards: list[str] = []
        notes: list[str] = []
        extra: list[str] = []
        eased: list[str] = []  # ADR 0067: classes that asked before and now just run (notes, never cards)
        asks = self.rules.asks
        if result.needs_confirm and result.intent in CARD_RULES:
            rule = CARD_RULES[result.intent]
            relaxed = (rule == DELETE and not asks.delete) or (rule == QUIT and not asks.quit)
            if rule == SEND_RULE and model_decides(action, ctx, raw, self.rules.send_taps):
                pass  # ADR 0072: a Return the structure can't place is hc.safety.return_model's to judge
            elif rule == SEND_RULE and _editor_return(action, ctx, self.rules):
                notes.append(
                    NEWLINE
                )  # policy 2026-12-23: a Return in an editor's document is a typed newline
            else:
                (eased if relaxed else cards).append(rule)  # ADR 0067: delete and quit just run
        no_element_click = UNREADABLE.intersection(raw) == {"unknown-target"} and (
            (action.verb is Verb.TAP and vision_pointer(ctx.resolver, action))
            or (action.verb is Verb.PUT and vision_typing(ctx.resolver, action))
        )
        if (
            not UNREADABLE.isdisjoint(raw) and not no_element_click
        ):  # human 2026-12-23: vision click, no element
            cards.append(FLOOR_UNKNOWN)
        oversized = OVERSIZED.intersection(raw)
        if oversized:  # ADR 0067: a tap into a long note or document in a normal window just runs
            relaxed = (oversized == {"oversized-field"} and not asks.unreadable
                       and long_text_tap(action, _target(action, ctx), ctx))  # fmt: skip
            (eased if relaxed else cards).append(FLOOR_OVERSIZED)
        if _unplaced(action, result.intent, result.needs_confirm, raw):
            (cards if asks.delete else eased).append(DELETE)
            extra.append(UNPLACED_REASON)
        money = spend.check(action, ctx)  # F188: independent of the classifier's single class
        if spend.PRESS in money:
            cards.append(SPEND)
        if spend.UNREADABLE in money:
            cards.append(FLOOR_UNKNOWN)
        extra.extend(money)
        sends = send.check(action, ctx)  # F188 H1: a send word in any language, or a send icon
        if send.PRESS in sends:
            cards.append(SEND_RULE)
        if send.UNREADABLE in sends:
            cards.append(FLOOR_UNKNOWN)
        extra.extend(sends)
        strict_send = False  # these send cards stay even when the user asked for a send (ADR 0081)
        floor = structural_floor(action, ctx) if result.intent is IC.NAVIGATE else None
        if floor is not None:  # ADR 0072 security pass HIGH: a structural search Return keeps the floors
            cards.append(SPEND if floor == "money" else SEND_RULE)
            extra.append(f"search:{floor}")
            strict_send = True
        if _control_return(action):  # security pass 2026-12-22 HIGH: a Return in a terminal is a send
            cards.append(SEND_RULE)
            extra.append(CONTROL_SEND_REASON)
            strict_send = True
        if _has_control(action):  # security pass 2026-12-22 MEDIUM
            cards.append(SEND_RULE)
            extra.append(CONTROL_TEXT_REASON)
            strict_send = True
        if _has_line_break(action):
            if line_break_runs(_target(action, ctx), action.app.bundle_id, self.rules):
                notes.append(NEWLINE)
            else:
                cards.append(SEND_RULE)
                extra.append("newline:send")
        if result.needs_confirm and not cards and not eased:
            notes.append(UNCERTAIN)
        notes += eased
        if result.intent is IC.CLOSE:
            notes.append(CLOSE)
        granted = grant.check(action, ctx.resolver)  # independent of the classifier's single class
        verdict = decide(kinds_of(action, ctx.resolver), (Situation.PERMISSION_PROMPT,)) if granted else None
        if granted and permission(granted) and verdict is not None and verdict.outcome is Outcome.DENY:
            # policy 2026-12-23: a permission prompt is the table's deny. Only a deny returns early (security
            # review HIGH): anything weaker keeps every card collected above and below.
            kept = tuple(r for r in (*reasons, *granted, *verdict.reasons) if REASON.fullmatch(r))
            return StageResult(verdict.outcome, verdict.rule_ids, tuple(dict.fromkeys(kept)))
        if granted and not grant.model_decides(granted):  # an unreadable label alone: grant_model
            cards.append(grant.GRANT_RULE)
            reasons += tuple(r for r in granted if REASON.fullmatch(r))
        if not is_english(ctx.ui_language):  # security review MEDIUM 1: a note beside any card too, so
            rule_id = _non_english_rule(action, raw)  # typed text stays redacted (dispatcher, progress feed)
            if rule_id is not None:
                notes.append(rule_id)
        if SEND_RULE in cards and not strict_send and asked_gate.send_runs(action, ctx):  # ADR 0081
            cards = [c for c in cards if c != SEND_RULE]
            notes.append(asked_gate.NOTE_RULE)
            if money_return(action, ctx):
                cards.append(SPEND)
        # the send flip (one rules value), M3 floor. Human 2026-12-25 "never ask" for sends (routing.toml
        # [planner] sends = "never_ask"): the strict send floors (a Return in a terminal, control characters,
        # the structural search floor) still ask: they run commands, they aren't messages
        if SEND_RULE in cards and not self.rules.send_taps and not strict_send:
            cards = [c for c in cards if c != SEND_RULE]  # every send reading (classifier, words, newline)
            notes.append(SEND_RULE)
            if money_return(action, ctx):
                cards.append(SPEND)
        reasons += (*extra, *(f"{NOTE}{n}" for n in notes))
        if cards:
            return StageResult(
                Outcome.CONFIRM_MUST, tuple(dict.fromkeys(cards)), tuple(dict.fromkeys(reasons))
            )
        return StageResult(Outcome.ALLOW, (), tuple(dict.fromkeys(f"{NOTE}{n}" for n in notes)))


def _editor_return(action: Action, ctx: GateContext, rules: ConfirmRules) -> bool:
    """keys return (exactly, no modifier) with the focus in a document text area of an editor app: the same
    facts a typed line break just runs on (confirm_rules.line_break_runs; docs/policy.md editor_text row)."""
    if action.verb is not Verb.KEYS or action.args.get("combo") not in ("return", "enter"):
        return False
    if action.app.bundle_id.casefold() not in rules.editors:  # security review LOW: never a web text area
        return False
    focus, ok = lookup(ctx.resolver, "focused")
    return ok and focus is not None and line_break_runs(focus, action.app.bundle_id, rules)


def _has_line_break(action: Action) -> bool:
    """Typed text with a line break can submit or send; scanned in full, not the capped prefix.

    Human 2026-12-24 (an email body asked for a send card): on the vision path typed and pasted text never
    presses Return: the client pastes every text but one plain character, and a line break is always pasted
    (HCClient CuInput), and a trailing line break is posted as its own `key Return`, judged on its field
    (hc.cu.calls._parts). So a line break inside vision text is a newline, never a send."""
    if action.verb is not Verb.PUT:
        return False
    text = str(action.args.get("text", ""))
    vision = action.args.get("cu") in ("type", "paste")
    # security pass HIGH A1/A2: text that is only line breaks is a Return; in a terminal, IDE or automation
    # app a pasted line break runs the line, so those keep the send rule
    if vision and text.strip("".join(LINE_BREAKS)) and not _high_risk(action):
        return False
    return any(c in LINE_BREAKS for c in str(action.args.get("text", "")))


def _high_risk(action: Action) -> bool:
    from hc.safety.risk import default_rules  # risk imports the gate's peers

    bundle = action.app.bundle_id.casefold()
    return any(bundle == b or bundle.startswith(b + ".") for b in default_rules().high_risk)


def default_stages(confirm: ConfirmRules | None = None) -> list[Any]:
    """Spec S-2 order: hard-deny first. The rules are read once per process (shared object). `confirm` is a
    test seam for a copy of rules/confirm.toml; production passes nothing."""
    from hc.safety.fence_text import FenceTextStage
    from hc.safety.focus_change import FocusChangeStage
    from hc.safety.grant_model import GrantModelStage
    from hc.safety.hard_deny import HardDenyStage, default_rules  # hard_deny imports this module's peers
    from hc.safety.label_stage import LabelStage
    from hc.safety.name_floor import NameFloorStage
    from hc.safety.policy_stage import PolicyStage
    from hc.safety.private_mode import PrivateModeStage
    from hc.safety.return_model import ReturnModelStage
    from hc.safety.risk import RiskStage
    from hc.safety.risk import default_rules as risk_rules
    from hc.safety.risk_model import RiskModelStage
    from hc.safety.scope import ScopeStage

    rules = confirm if confirm is not None else confirm_rules.default_rules()
    # Risk (F045) sits right after always-confirm and right before the floor. Fence text (F047 Rev 4) sits
    # right after hard-deny, then permission labels (F040). The risk stage keeps per-turn memory, so build one
    # Gate from this list per session and reuse it (F030).
    # Private mode (F042) sits with labels, scope and claims (spec S-2) and only ever denies.
    # risk_model (F092) is the risk check's model call; since F187 it runs last and only once an earlier stage
    # asked confirm_must (`only_after_card`), so a just-runs action never costs a model call or gets a card.
    # Focus change (F053) sits right after private mode: a bring-forward is judged as a focus change.
    # F063 removed F062's temporary pre-undo typing stage (undo exists now).
    # Grant model (music-fixes, human 2026-12-22) sits right after always-confirm: an unreadable label in a
    # real dialog asks only when the decisions model says it may grant something (or can't answer in time).
    # Return model (return-smart, ADR 0072) sits right after it: a Return in a field the structure can't place
    # just runs only when the decisions model says it only searches.
    # Policy (docs/policy.md, ADR 0074) sits right after fence text: the table's own rows (password managers,
    # permission prompts, CAPTCHAs, the payment step, unsaved work); it only ever denies or asks.
    return [HardDenyStage(default_rules()), FenceTextStage(), PolicyStage(send_taps=rules.send_taps),
            LabelStage(), ScopeStage(),
            PrivateModeStage(), FocusChangeStage(), AlwaysConfirmStage(rules), GrantModelStage(),
            ReturnModelStage(send_taps=rules.send_taps),
            RiskStage(risk_rules(), asks=rules.asks),
            NameFloorStage(send_taps=rules.send_taps, asks=rules.asks), RiskModelStage()]  # fmt: skip


__all__ = ["ALWAYS_CONFIRM_RULES", "NOTE_RULES", "OMNIBOX_RETURN", "AlwaysConfirmStage", "IntentClass",
           "default_stages", "is_english"]  # fmt: skip
