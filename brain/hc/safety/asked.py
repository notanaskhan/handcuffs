"""Phase A (docs/general-agent.md § 7, ADR 0081): what the user's own words asked for, once per task.

The task text and its follow-ups are the user's speech (or the CLI user's typed task). `facts(texts)` reads
them
with a small pure function and returns `AskedFacts`; hc.session.Session.hear stores it in GateContext.asked.
The
model never sets it, screen text never reaches it, and a carried task's "(it ended: <the model's summary>)" is
cut off before reading (hc.session.follow_ups.carry).

The send class (always_confirm.send, name_floor.send / submit, a Return or typed line break that sends) just
runs
for the task, with `note:always_confirm.send_asked`, when `send_runs`:
- the words asked for a send: a clause that starts (after fillers like "please", "can you", "and then") with
  a send verb: send, message, text, email, reply, respond, post, DM, forward, share, tell, ask, invite,
  submit,
  let ... know, ping (and a few forms in Spanish, French, German, Italian, Portuguese and Dutch). The effect
  is
  judged, never an app: "ask ChatGPT ..." and "message Sam" are the same rule;
- and the words named a recipient (a name, "my mom", an email address, "me") or referred to the open
  conversation ("reply", "here", "this chat", "him", "them", "submit this form");
- and they named at most MAX_RECIPIENTS people (a group word like "everyone" or "the team" counts as many);
- and no send verb was negated or drafted ("don't send", "draft a reply", "without sending").
Anything else keeps today's ask. Words only ever lower the send class: never money, deletes, grants,
passwords,
CAPTCHAs, the payment step, unreadable facts or a terminal's Return.

Unrecognised languages and phrasings fail closed (no send recognised: the card). Known gap (Phase B): whether
the
recipient on screen is the one named, and a recipient that came from on-screen text, are not checked here.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from hc.core.match import normalise

MAX_RECIPIENTS: Final = 5
WORDS_MAX: Final = 4000  # characters read per text (the task cap is 2000)
NOTE_RULE: Final = "always_confirm.send_asked"
CARRIED: Final = "\n\nPrevious task: "  # hc.session.follow_ups.carry
ENDED: Final = " (it ended: "

# Imperative send verbs, folded (no accents). Direct: the next word can be the recipient ("message Sam").
DIRECT: Final = frozenset({
    "message", "msg", "text", "txt", "email", "e-mail", "mail", "dm", "tell", "ask", "ping", "invite",
    "notify", "whatsapp", "wa", "sms", "imessage",
    "escribele", "mandale", "enviale", "dile", "preguntale", "avisale",  # es
    "ecris", "ecrivez", "dis", "demande", "previens",  # fr
    "schreib", "schreibe", "frag", "frage", "sag", "sage",  # de
    "scrivi", "chiedi", "di",  # it
    "escreve", "escreva", "pergunta", "pergunte", "diga", "avisa", "avise",  # pt
    "vraag", "zeg",  # nl
})  # fmt: skip
# Indirect: the recipient comes after "to" / "with" / "a" ("send it to Sam", "share this with Sam").
INDIRECT: Final = frozenset({
    "send", "resend", "forward", "share", "post", "reply", "respond", "submit", "write", "tweet", "comment",
    "envia", "enviar", "manda", "mandar", "responde", "contesta", "reenvia", "comparte", "publica",  # es
    "envoie", "envoyer", "envoyez", "reponds", "repondez", "transfere", "partage", "publie",  # fr
    "schick", "schicke", "sende", "antworte", "teile", "leite",  # de
    "invia", "rispondi", "inoltra", "condividi",  # it
    "envie", "mande", "responda", "encaminha", "compartilha",  # pt
    "stuur", "verstuur", "antwoord", "deel",  # nl
})  # fmt: skip
VERBS: Final = DIRECT | INDIRECT
# A reply verb alone refers to the open conversation.
REPLIES: Final = frozenset({"reply", "respond", "responde", "contesta", "reponds", "repondez", "antworte",
                            "rispondi", "responda", "antwoord"})  # fmt: skip
FILLERS: Final = frozenset({
    "please", "pls", "plz", "can", "could", "would", "will", "you", "kindly", "just", "now", "quickly", "go",
    "ahead", "and", "then", "also", "i", "want", "need", "to", "like", "id", "i'd", "hey", "ok", "okay",
    "yes",
    "so", "maybe", "try", "let's", "lets", "quick", "por", "favor", "puedes", "s'il", "te", "plait",
    "bitte", "mal", "kannst", "du", "per", "favore", "puoi", "voce", "pode", "alsjeblieft", "y", "et", "und",
    "e", "en", "luego", "puis", "dann", "poi", "depois", "daarna",
})  # fmt: skip
NEGATIONS: Final = frozenset({
    "don't", "dont", "do not", "not", "never", "no", "without", "nicht", "nie", "kein", "pas", "jamais",
    "non",
    "nao", "niet", "nunca", "draft", "drafts", "prepare", "compose", "but", "except", "before",
})  # fmt: skip
# Words that refer to the open conversation or the thing in front ("reply here", "post this", "tell him").
HERE: Final = frozenset({
    "here", "this", "it", "him", "her", "them", "back", "aqui", "ici", "hier", "qui", "hem", "haar", "lui",
    "ihm", "ihnen",
})  # fmt: skip
HERE_PHRASES: Final = ("this chat", "this conversation", "this thread", "this channel", "this email",
                       "this message", "this form", "the form", "this post", "the thread", "this page",
                       "in here", "same chat")  # fmt: skip
# Not a recipient: articles, objects of the send, the user's own question words.
NOT_NAMES: Final = frozenset({
    "a", "an", "the", "some", "any", "my", "your", "our", "his", "their", "that", "these", "those", "what",
    "how", "why", "when", "where", "who", "which", "if", "whether", "about", "saying", "says", "say", "with",
    "to", "for", "of", "on", "in", "at", "message", "messages", "email", "emails", "text", "note", "link",
    "file", "photo", "picture", "reply", "response", "answer", "update", "quick", "short", "new", "un", "una",
    "une", "ein", "eine", "einen", "uno", "um", "uma", "een", "el", "los", "las", "die", "der", "das", "de",
    "du", "des", "il", "lo", "o", "os", "het", "que", "dass", "che", "dat", "mensaje", "correo", "nachricht",
    "messaggio", "mensagem", "bericht", "and", "or", "&", "then", "is", "are", "was",
})  # fmt: skip
POSSESSIVES: Final = frozenset({"my", "our", "mi", "mon", "ma", "mes", "mein", "meine", "meinem", "meiner",
                                "mio", "mia", "meu", "minha", "mijn"})  # fmt: skip
MANY: Final = frozenset({
    "everyone", "everybody", "team", "group", "channel", "contacts", "list", "followers", "friends",
    "family", "company", "class", "todos", "todas", "tous", "toutes", "alle", "tutti", "iedereen",
})  # fmt: skip
SELF: Final = frozenset({"me", "myself", "mi", "moi", "mich", "mir", "mim"})
TO: Final = frozenset({"to", "with", "a", "an", "para", "pour", "avec", "con", "mit", "naar", "met", "aan"})
JOINERS: Final = frozenset({"and", ",", "&", "y", "et", "und", "e", "en", "plus"})
OBJECT_STARTS: Final = frozenset({"a", "an", "the", "this", "that", "my", "our", "un", "una", "une", "ein",
                                  "eine", "einen", "een", "um", "uma"})  # fmt: skip
STOPS: Final = frozenset({"that", "saying", "about", "if", "whether", "what", "how", "why", "when", ":",
"the",
                          "a", "an", "que", "dass", "che", "dat", "telling", "asking", "to"})  # fmt: skip
QUESTION_STARTS: Final = frozenset({
    "what", "what's", "whats", "who", "who's", "when", "where", "why", "how", "which", "is", "are", "does",
    "do", "did", "was", "were", "will", "should", "que", "cual", "como", "quien", "donde", "cuando", "quoi",
    "comment", "qui", "ou", "quand", "pourquoi", "wie", "wer", "wo", "wann", "warum", "cosa", "chi",
    "dove", "perche", "quanto", "quem", "onde", "wat", "waar", "hoeveel",
})  # fmt: skip
QUESTION_PHRASES: Final = ("tell me", "let me know", "check", "find out", "look up", "show me", "read me",
                           "how many", "how much", "dime", "dis-moi", "sag mir", "dimmi", "me diga",
                           "vertel me")  # fmt: skip
_TOKEN = re.compile(r"[\w@.+'-]+|[,&:]")
_CLAUSE = re.compile(r"[.;!?¿¡\n]+|\bthen\b")


@dataclass(frozen=True, slots=True)
class AskedFacts:
    """What the user's words asked for in this task (never the model's, never the screen's)."""

    asked_send: bool = False  # a send verb, not negated or drafted
    named: bool = False  # a recipient was named ("Sam", "my mom", "sam@x.com", "me")
    here: bool = False  # the words referred to the open conversation ("reply", "here", "this chat")
    recipients: int = 0  # how many recipients were named (MAX_RECIPIENTS + 1 for a group word)
    question: bool = False  # the user asked a question or to be told something (the answer needs a look)

    def __post_init__(self) -> None:
        if not all(type(v) is bool for v in (self.asked_send, self.named, self.here, self.question)):
            raise TypeError("AskedFacts flags must be bools")
        if type(self.recipients) is not int or self.recipients < 0:
            raise TypeError("AskedFacts.recipients must be a non-negative int")

    @property
    def send_runs(self) -> bool:
        """The send class just runs: asked, aimed at someone named or the open conversation, few people."""
        return self.asked_send and (self.named or self.here) and self.recipients <= MAX_RECIPIENTS


NOTHING: Final = AskedFacts()


def user_words(text: str) -> tuple[str, ...]:
    """The user's own words in a task text: a carried task's previous text stays, the model's summary of how
    it ended (`(it ended: ...)`) is cut off (it can echo screen text)."""
    if not isinstance(text, str):
        return ()
    head, sep, previous = text[:WORDS_MAX].partition(CARRIED)
    if not sep:
        return (head,)
    return (head, previous.split(ENDED, 1)[0])


def _tokens(clause: str) -> list[str]:
    return _TOKEN.findall(normalise(clause))


def _negated(tokens: list[str], at: int) -> bool:
    before = tokens[max(0, at - 4) : at]
    return any(t in NEGATIONS for t in before) or " ".join(before[-2:]) == "do not"


def _names(tokens: list[str]) -> tuple[int, bool]:
    """(recipient count, here) for the words at a recipient position: names joined by "and" or commas, "my
    mom", an email address, "me"; a group word counts as many; a pronoun is the open conversation."""
    count, i = 0, 0
    while i < len(tokens):
        t = tokens[i]
        if t in MANY:
            return MAX_RECIPIENTS + 1, False
        if t in HERE and count == 0:
            return 0, True
        if t in POSSESSIVES:
            if i + 1 >= len(tokens) or tokens[i + 1] in NOT_NAMES or tokens[i + 1] in VERBS:
                break
            i += 1
            if tokens[i] in MANY:
                return MAX_RECIPIENTS + 1, False
        elif t not in SELF and "@" not in t and (t in NOT_NAMES or t in VERBS or t in STOPS or t == ","):
            break
        count += 1
        i += 1
        if i < len(tokens) and tokens[i] in JOINERS:
            i += 1
            continue
        break
    return count, False


def _recipient(tokens: list[str]) -> tuple[int, bool]:
    """(recipients, here) of the send verb at tokens[0]."""
    verb, rest = tokens[0], tokens[1:]
    if not rest:
        return 0, verb in REPLIES
    if not MANY.isdisjoint(rest[:4]):
        return MAX_RECIPIENTS + 1, False  # "message everyone", "email the team", "post in the group"
    first = rest[0]
    if (first not in NOT_NAMES or first in POSSESSIVES) and first not in HERE and first not in VERBS:
        object_next = len(rest) > 1 and rest[1] in OBJECT_STARTS  # "send Sam a message"
        if verb in DIRECT or object_next or "@" in first:
            count, _ = _names(rest)
            if count:
                return count, False
    for i, t in enumerate(rest):  # "send it to Sam", "share this with Sam and Alex", "a message to Sam"
        if t in TO and i + 1 < len(rest):
            count, here = _names(rest[i + 1 :])
            if count or here:
                return count, here
    if first in HERE:
        return 0, True  # "reply here", "post this", "submit it", "tell him"
    return 0, verb in REPLIES  # a reply goes to the open conversation


def _starts(clause: list[str]) -> list[int]:
    """Where a send verb starts a request: at the clause start or after "and" / a comma, past fillers."""
    found, fresh = [], True
    for i, t in enumerate(clause):
        if t in JOINERS:
            fresh = True
        elif t in FILLERS:
            continue
        else:
            let = t == "let" and "know" in clause[i + 2 : i + 5]  # "let Sam know"
            if fresh and (t in VERBS or let):
                found.append(i)
            fresh = False
    return found


def _question(clauses: list[list[str]], raw: str) -> bool:
    if "?" in raw or "¿" in raw:
        return True
    folded = " ".join(" ".join(c) for c in clauses)
    if any(re.search(rf"(?<![\w'-]){re.escape(p)}(?![\w'-])", folded) for p in QUESTION_PHRASES):
        return True
    return any(c and c[0] in QUESTION_STARTS for c in clauses)


def _has_phrase(folded: str, phrases: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<![\w'-]){re.escape(p)}(?![\w'-])", folded) for p in phrases)


def facts(texts: Iterable[str]) -> AskedFacts:
    """AskedFacts from the task text and its follow-ups, in order. Pure; reads nothing else."""
    send, negated, named, here, count, question = False, False, False, False, 0, False
    for text in texts:
        for words in user_words(text):
            clauses = [_tokens(c) for c in _CLAUSE.split(words) if c.strip()]
            question = question or _question(clauses, words)
            here = here or _has_phrase(" ".join(" ".join(c) for c in clauses), HERE_PHRASES)
            for clause in clauses:
                negated = negated or any(t in VERBS and _negated(clause, i) for i, t in enumerate(clause))
                for at in _starts(clause):
                    tokens = clause[at:]
                    if tokens[0] == "let":
                        tokens = ["tell", *tokens[1:]]
                    if tokens[0] in ("tell", "ask") and tokens[1:2] == ["me"]:
                        continue  # "tell me ...": a question to Atlas, not a send
                    send = True
                    got, g_here = _recipient(tokens)
                    count, named, here = count + got, named or got > 0, here or g_here
    return AskedFacts(asked_send=send and not negated, named=named, here=here, recipients=count,
                      question=question)  # fmt: skip


__all__ = ["MAX_RECIPIENTS", "NOTE_RULE", "NOTHING", "AskedFacts", "facts", "user_words"]
