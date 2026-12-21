"""Word lists per UI locale, read in any UI language (F188: pay words, send words). Single purpose: match.

A list is `{locale: "entry, entry, ..."}`. An entry is folded at import, then:
- Latin script (ASCII after folding): a whole token of the normalised text with ø/ł/æ/œ/đ/ß/þ/ı folded, or
  a phrase of tokens ("un don", "tra loi"). So "Köp" -> kop, "Zapłać" -> zaplac, "Gửi" -> gui.
- Other scripts: a substring of `script_fold(raw)`, so inflections and particles around it still match
  ("注文を確定する", "Оформить заказ", "إتمام الطلب").
- `=entry`: only when a whole field is exactly that (a short or shared word: "comment", "共有").
- `!entry`: an exclusion, blanked out of the text before matching ("Отправленные", the Sent folder, isn't
  "отправить"; "내보내기", export, isn't "보내기"; "Đã gửi", sent, isn't "gửi").

`script_fold` (F188 security fix M2): NFKD, format characters and casefold as label_words.fold, plus
tatweel (U+0640) dropped, and spaces and joining punctuation (dashes, connectors like "_", ".", "·", "・")
inside a run of non-Latin letters dropped ("購 入" -> 購入, "شـراء" -> شراء, "Отпр-авить" -> отправить,
"送·信" -> 送信; F188 security re-check). A kept Thai or Devanagari mark counts as a letter of the run.
Combining marks are dropped except on Thai and Devanagari (there they are letters: "ซื้อ" must not read as
"ซอ"); the Devanagari nukta is dropped (ख़ reads as ख).
`mixed_script(text)` (M2): a run of letters that mixes Latin, Cyrillic, Greek or another look-alike script
("Оплaтить" with a Latin a, "заkaз") can't be read: hc.safety.spend makes it one tap (`name_floor.unknown`).
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping

from hc.core.match import FIELD_CAP, normalise
from hc.safety.label_words import latin_fold, tokens

TATWEEL, NUKTA = "ـ", "़"
_KEEP_MARKS = frozenset({"THAI", "DEVANAGARI"})
_LOOK_ALIKE = frozenset({"LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "COPTIC"})
_ASCII_WORDS = re.compile(r"[a-z0-9' -]+")


def _script(c: str) -> str:
    name = unicodedata.name(c, "")
    return name.split(" ", 1)[0] if name else ""


_JOIN_MARKS = frozenset(".\u00b7\u2027\u30fb\u2024\u2022")  # period, middle dots, bullets
_JOIN_CATEGORIES = frozenset({"Pd", "Pc"})


def _other_letter(c: str) -> bool:
    return not c.isascii() and (c.isalpha() or unicodedata.category(c) in ("Mn", "Mc"))


def _joiner(c: str) -> bool:
    """A space or joining punctuation, dropped when it sits inside a run of non-Latin letters."""
    return c.isspace() or c in _JOIN_MARKS or unicodedata.category(c) in _JOIN_CATEGORIES


def script_fold(text: str) -> str:
    """The other-script reading of one field (module docstring)."""
    kept: list[str] = []
    base = ""
    for c in unicodedata.normalize("NFKD", text):
        category = unicodedata.category(c)
        if category == "Cf" or c in (TATWEEL, NUKTA):
            continue
        if category == "Mn":
            if base in _KEEP_MARKS:
                kept.append(c)
            continue
        base = _script(c) if c.isalpha() else ""
        kept.append(c)
    folded = "".join(kept).casefold()
    out: list[str] = []
    for i, c in enumerate(folded):
        if _joiner(c) and out and _other_letter(out[-1]):
            following = next((f for f in folded[i + 1 :] if not _joiner(f)), "")
            if following and _other_letter(following):
                continue  # a space or joining mark inside a run of non-Latin letters
        out.append(c)
    return "".join(out)


def mixed_script(text: str) -> bool:
    """A run of letters (marks and format characters skipped) holding two look-alike scripts."""
    scripts: set[str] = set()
    for c in unicodedata.normalize("NFKC", text[:FIELD_CAP]):
        if unicodedata.category(c) in ("Mn", "Me", "Cf"):
            continue
        if not c.isalpha():
            scripts.clear()
            continue
        script = _script(c)
        if script in _LOOK_ALIKE:
            scripts.add(script)
            if len(scripts) > 1:
                return True
    return False


def _latin(entry: str) -> str | None:
    """The entry's Latin token form ("s'abonner" -> "s abonner"), or None for another script."""
    folded = latin_fold(normalise(entry)) if entry.isascii() else latin_fold(_fold_latin(entry))
    return " ".join(tokens(folded)) if _ASCII_WORDS.fullmatch(folded) else None


def _fold_latin(entry: str) -> str:
    """Latin letters with diacritics, folded without the look-alike table (so Greek stays Greek)."""
    decomposed = unicodedata.normalize("NFKD", entry)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn").casefold()


class LocaleWords:
    """One word list over many locales; `match` reads raw fields (as shown) in any UI language."""

    def __init__(self, by_locale: Mapping[str, str]) -> None:
        self.locales = frozenset(by_locale)
        words: set[str] = set()
        phrases: set[str] = set()
        script: set[str] = set()
        exact: set[str] = set()
        skip_latin: set[str] = set()
        skip_script: set[str] = set()
        for text in by_locale.values():
            for raw in (e.strip() for e in text.split(",")):
                if not raw:
                    continue
                mark, entry = (raw[0], raw[1:].strip()) if raw[0] in "=!" else ("", raw)
                latin = _latin(entry)
                form = latin if latin is not None else script_fold(entry)
                if not form:
                    raise ValueError(f"empty word list entry: {raw!r}")
                if mark == "=":
                    exact.add(form)
                elif mark == "!":
                    (skip_latin if latin is not None else skip_script).add(form)
                elif latin is not None:
                    (phrases if " " in latin else words).add(latin)
                else:
                    script.add(form)
        self.words, self.phrases, self.exact = frozenset(words), tuple(sorted(phrases)), frozenset(exact)
        self.script = tuple(sorted(script))
        self.skip_latin, self.skip_script = tuple(sorted(skip_latin)), tuple(sorted(skip_script))

    def _latin_hit(self, field: str) -> bool:
        joined = f" {' '.join(tokens(latin_fold(normalise(field))))} "
        if joined.strip() in self.exact:
            return True
        for skip in self.skip_latin:
            joined = joined.replace(f" {skip} ", " ")
        words = joined.split()
        return any(w in self.words for w in words) or any(f" {p} " in joined for p in self.phrases)

    def _script_hit(self, field: str) -> bool:
        folded = script_fold(field).strip()
        if folded in self.exact:
            return True
        for skip in self.skip_script:
            folded = folded.replace(skip, " ")
        return any(w in folded for w in self.script)

    def match(self, raw: Iterable[str]) -> bool:
        """Whether any field (each capped at FIELD_CAP) holds a listed word, in any locale."""
        fields = [f[:FIELD_CAP] for f in raw if f]
        return any(self._latin_hit(f) or self._script_hit(f) for f in fields)


__all__ = ["LocaleWords", "mixed_script", "script_fold"]
