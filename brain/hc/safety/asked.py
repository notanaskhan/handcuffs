"""Phase A (docs/general-agent.md § 7, ADR 0081 and its security pass): what the user's own words asked for.

The task text and its follow-ups are the user's speech (or the CLI user's typed task). A Fast-role model reads
ONLY those words (hc.session.asked_read; never screen, page or planner text) into a bounded JSON reply, and
`from_reply` turns it into `AskedFacts` here, failing closed: anything malformed, a timeout, a send whose
recipient came from the screen or is unclear, a negation or a hold, more than MAX_RECIPIENTS people: nothing
is
asked and the cards stay. hc.session.heard stores the result in GateContext.asked; the gate's helper is
hc.safety.asked_gate.send_runs.

`held(texts)` is a small deterministic override that can only ever remove permission: a negation or hold word
(not, don't, never, no, wait, hold, until, myself, unsent, never mind, before sending, draft, and their common
forms in Spanish, French, German, Italian, Portuguese and Dutch) anywhere in the task's words, when any of
them has a send-ish word, blocks every send of the task, whatever the model said. "reply all" (and its forms)
counts as many people.

`budget` is how many sends the words asked for (named or open-conversation sends); each posted asked send
spends one (hc.session.heard.spent), and at 0 the card returns. `names` are the recipients exactly as the user
said them (a typed recipient must contain one: hc.cu.recipient).
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final

from hc.core.match import normalise

MAX_RECIPIENTS: Final = 5
MANY: Final = MAX_RECIPIENTS + 1
NOTE_RULE: Final = "always_confirm.send_asked"
CARRIED: Final = "\n\nPrevious task: "  # hc.session.follow_ups.carry
ENDED: Final = " (it ended: "
WORDS_MAX: Final = 4000
NAME_MAX: Final = 80
NAMES_MAX: Final = 12
SENDS_MAX: Final = 8
SOURCES: Final = frozenset({"named", "open_conversation", "from_screen", "unclear"})
ASKED_SOURCES: Final = frozenset({"named", "open_conversation"})

# The override's words, folded (no accents), as whole words; phrases are matched as word runs. "Draft" is not
# a hold (human 2026-12-24: "draft an email and send it" must send); "just draft it" is the model's to read.
HOLD_WORDS: Final = frozenset({
    "not", "don't", "dont", "never", "no", "wait", "hold", "until", "till", "myself", "unsent", "nunca",
    "espera", "esperate", "hasta", "ne", "pas", "jamais", "attends",
    "attendez",
    "nicht", "nie", "kein", "keine", "warte", "warten", "bis", "selbst", "non", "mai",
    "aspetta", "nao", "espere", "ate", "niet", "nooit", "wacht", "zelf",
    # (everyday words like "check", "first", "para" stay out: they'd turn ordinary requests into cards)
    "cancel", "cancels", "stop", "abort", "scratch", "forget", "review", "approve", "cancela", "cancelar",
    "parar", "revisa", "revisar", "annule", "annuler", "arrete", "abbrechen", "stopp", "gepruft", "prufen",
    "annulla", "ferma", "cancele", "annuleer", "stoppen",
})  # fmt: skip
HOLD_PHRASES: Final = ("never mind", "nevermind", "before sending", "before you send", "scratch that",
                       "forget it", "let me review", "let me check", "let me see", "ask me first",
                       "check with me", "show me first", "show me before", "wait for my", "yo mismo",
                       "sin enviar", "moi-meme", "moi meme", "avant d'envoyer", "io stesso",
                       "prima di inviare", "eu mesmo", "antes de enviar", "bevor du",
                       "voordat je")  # fmt: skip
SENDISH: Final = frozenset({
    "send", "message", "text", "email", "e-mail", "mail", "reply", "respond", "post", "dm", "forward",
    "share",
    "tell", "ask", "invite", "submit", "enter", "return", "press", "write",
    "envia", "enviar", "envies", "manda", "mandar", "mandale", "escribe", "escribele", "responde", "contesta",
    "dile", "envoie", "envoyer", "envoies", "ecris", "reponds", "dis", "transfere", "partage",
    "schick", "schicke", "schicken", "sende", "senden", "schreib", "schreibe", "antworte", "sag",
    "invia", "inviare", "scrivi", "rispondi", "inoltra", "envie", "mande", "escreve", "escreva",
    "responda", "stuur", "verstuur", "schrijf", "antwoord", "zeg", "ping", "msg", "whatsapp", "imessage",
    "slack", "dm's", "pm",
})  # fmt: skip
DRAFT_WORDS: Final = frozenset({"draft", "drafts", "borrador", "brouillon", "entwurf", "bozza", "rascunho",
                                "concept"})  # fmt: skip
SEND_VERBS: Final = frozenset({"send", "sent", "envia", "enviar", "envialo", "enviala", "envie", "envoie",
                               "envoyer", "schick", "schicke", "schicken", "sende", "senden", "invia",
                               "inviare", "inviala", "invialo", "mande", "stuur", "verstuur"})  # fmt: skip
REPLY_ALL: Final = ("reply all", "reply to all", "reply to everyone", "responder a todos", "repondre a tous",
                    "allen antworten", "rispondi a tutti", "antwoord allen",
                    "allen beantwoorden")  # fmt: skip
_TOKEN = re.compile(r"[\w'-]+")


@dataclass(frozen=True, slots=True)
class AskedFacts:
    """What the user's words asked for in this task (never the planner's, never the screen's)."""

    budget: int = 0  # asked sends left (named or open-conversation sends, minus the ones posted)
    recipients: int = 0  # people the asked sends go to (MANY for a group or "reply all")
    names: tuple[str, ...] = ()  # the recipients exactly as the user said them
    here: bool = False  # at least one asked send goes to the open conversation
    question: bool = False  # the user asked a question or to be told something (the answer needs a look)
    read: bool = False  # the words were read (a well-formed reply); False: unknown, so treated as a question

    def __post_init__(self) -> None:
        if not all(type(v) is bool for v in (self.here, self.question, self.read)):
            raise TypeError("AskedFacts flags must be bools")
        if not all(type(v) is int and v >= 0 for v in (self.budget, self.recipients)):
            raise TypeError("AskedFacts counts must be non-negative ints")
        if type(self.names) is not tuple or not all(type(n) is str for n in self.names):
            raise TypeError("AskedFacts.names must be a tuple of str")

    @property
    def send_runs(self) -> bool:
        """An asked send is left, to at most MAX_RECIPIENTS people."""
        return self.budget > 0 and self.recipients <= MAX_RECIPIENTS

    def spent(self, n: int) -> AskedFacts:
        """The same facts with `n` asked sends already posted."""
        return AskedFacts(budget=max(0, self.budget - n), recipients=self.recipients, names=self.names,
                          here=self.here, question=self.question, read=self.read)  # fmt: skip

    def without_sends(self) -> AskedFacts:
        return AskedFacts(question=self.question, read=self.read)

    @property
    def needs_look(self) -> bool:
        """The answer needs a look: a question, or words that couldn't be read."""
        return self.question or not self.read


NOTHING: Final = AskedFacts()


def user_words(text: str) -> tuple[str, ...]:
    """The user's own words in a task text: a carried task's previous text stays, the planner's summary of how
    it ended (`(it ended: ...)`) is cut off (it can echo screen text)."""
    if not isinstance(text, str):
        return ()
    head, sep, previous = text[:WORDS_MAX].partition(CARRIED)
    if not sep:
        return (head,)
    return (head, previous.split(ENDED, 1)[0])


def own_words(text: str) -> tuple[str, ...]:
    """Re-check MEDIUM: only this task's new words (a carried previous task never grants a send again); the
    previous task's words still count for holds (`held` reads `user_words`)."""
    if not isinstance(text, str):
        return ()
    return (text[:WORDS_MAX].partition(CARRIED)[0],)


def words_of(texts: Iterable[str]) -> tuple[str, ...]:
    return tuple(w for t in texts for w in user_words(t))


def _folded(text: str) -> tuple[list[str], str]:
    tokens = _TOKEN.findall(normalise(text))
    return tokens, " " + " ".join(tokens) + " "


def held(texts: Iterable[str]) -> bool:
    """The override: a hold or negation word anywhere in the task's words (the text or a follow-up) when any
    of them has a send-ish word. Only ever removes permission."""
    read = [_folded(text) for text in words_of(texts)]
    for tokens, _ in read:  # re-check HIGH 3: a text made only of hold words ("cancel", "wait", "stop") holds
        if tokens and all(
            t in HOLD_WORDS or t in {"that", "it", "please", "actually", "now"} for t in tokens
        ):
            return True
    if all(SENDISH.isdisjoint(tokens) for tokens, _ in read):
        return False
    # "draft" holds unless the same words also say send (human 2026-12-24: "draft an email and send it")
    drafted = any(not DRAFT_WORDS.isdisjoint(tokens) for tokens, _ in read)
    if drafted and all(SEND_VERBS.isdisjoint(tokens) for tokens, _ in read):
        return True
    return any(not HOLD_WORDS.isdisjoint(tokens) or any(f" {p} " in joined for p in HOLD_PHRASES)
               for tokens, joined in read)  # fmt: skip


def reply_all(texts: Iterable[str]) -> bool:
    return any(f" {p} " in _folded(t)[1] for t in words_of(texts) for p in REPLY_ALL)


def _send(item: object) -> tuple[str, tuple[str, ...], int] | None:
    if not isinstance(item, Mapping) or set(item) != {"recipients", "source", "count_estimate"}:
        return None
    source, names, count = item["source"], item["recipients"], item["count_estimate"]
    if source not in SOURCES or type(count) is not int or not 0 <= count <= 1000:
        return None
    if not isinstance(names, list) or len(names) > NAMES_MAX:
        return None
    if not all(type(n) is str and 0 < len(n.strip()) <= NAME_MAX for n in names):
        return None
    return str(source), tuple(n.strip() for n in names), count


def from_reply(reply: object, texts: Iterable[str]) -> AskedFacts:
    """AskedFacts from the model's reply about these texts. Fail closed: NOTHING (or the question alone)."""
    if not isinstance(reply, Mapping) or set(reply) != {"sends", "negated_or_held", "question"}:
        return NOTHING
    sends, negated, question = reply["sends"], reply["negated_or_held"], reply["question"]
    if type(negated) is not bool or type(question) is not bool or not isinstance(sends, list):
        return NOTHING
    if len(sends) > SENDS_MAX:
        return AskedFacts(question=question, read=True)
    parsed = [_send(s) for s in sends]
    said = tuple(texts)
    if negated or any(p is None for p in parsed) or held(said):
        return AskedFacts(question=question, read=True)
    rows = [p for p in parsed if p is not None]
    if not rows or any(source not in ASKED_SOURCES for source, _, _ in rows):
        return AskedFacts(
            question=question, read=True
        )  # a recipient from the screen or unclear: nothing is asked
    if any(source == "named" and not row_names for source, row_names, _ in rows):
        return AskedFacts(question=question, read=True)  # "named" with nobody named: unclear
    names = tuple(dict.fromkeys(n for _, row_names, _ in rows for n in row_names))
    count = sum(max(c, len(row_names), 1) for _, row_names, c in rows)
    if reply_all(said):
        count = MANY
    here = any(source == "open_conversation" for source, _, _ in rows)
    return AskedFacts(
        budget=len(rows), recipients=min(count, MANY), names=names, here=here, question=question, read=True
    )


__all__ = ["MAX_RECIPIENTS", "NOTE_RULE", "NOTHING", "AskedFacts", "from_reply", "held", "user_words",
           "words_of"]  # fmt: skip
