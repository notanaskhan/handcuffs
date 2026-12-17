"""Findings, fingerprints and the printed form for `make hygiene` (F174, contract §1.4).

Nothing here prints a matched value: a finding carries only the rule, where, the masked and escaped path,
a line number and a fingerprint.
"""

import hashlib
import unicodedata
from dataclasses import dataclass

from hc.cli.hygiene.rules import Detectors

_ESCAPE_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp", "Cs", "Co", "Cn"})


def fp(rule: str, value: str) -> str:
    """First 12 hex of a salted sha256: groups findings, never shows the value."""
    data = f"hc-hygiene-v1\0{rule}\0{value}".encode("utf-8", "surrogateescape")
    return hashlib.sha256(data).hexdigest()[:12]


def escape(text: str) -> str:
    """Printable form of a path: undecodable bytes as \\xNN; controls, bidi, zero-width, separators,
    surrogates, private-use and unassigned code points as \\uNNNN; a backslash doubled."""
    out = []
    for ch in text:
        code = ord(ch)
        if 0xDC80 <= code <= 0xDCFF:  # a byte that wasn't UTF-8 (surrogateescape)
            out.append(f"\\x{code - 0xDC00:02x}")
        elif ch == "\\":
            out.append("\\\\")
        elif unicodedata.category(ch) in _ESCAPE_CATEGORIES:
            out.append(f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}")
        else:
            out.append(ch)
    return "".join(out)


@dataclass(frozen=True)
class Finding:
    rule: str
    where: str  # 12-hex commit or object id, "worktree" or "ref"
    path: str  # raw path (or @pseudo-path), used for allow-list matching
    shown: str  # masked and escaped, the only form printed
    line: int
    fp: str
    order: int
    head: bool = False


class Collector:
    """Turns hits into findings, one per (rule, path, fp) and source (history, ref or worktree)."""

    def __init__(self, detectors: Detectors) -> None:
        self.det = detectors
        self.found: dict[tuple[str, str, str, str], Finding] = {}
        self.binary = 0
        self._lines: set[int] = set()  # hash((path, line)) of history lines already scanned

    def shown(self, path: str) -> str:
        return escape(self.det.mask(path))

    def add(
        self, rule: str, where: str, path: str, line: int, value: str, order: int, shown: str = ""
    ) -> None:
        source = where if where in ("worktree", "ref") else "history"
        key = (source, rule, path, fp(rule, value))
        if key not in self.found:
            self.found[key] = Finding(rule, where, path, shown or self.shown(path), line, key[3], order)

    def path(self, where: str, path: str, order: int) -> None:
        for hit in self.det.scan(path):
            self.add(hit.rule, where, path, 0, hit.value, order)

    def text(self, where: str, path: str, text: str, order: int) -> None:
        for hit in self.det.scan(text):
            self.add(hit.rule, where, path, hit.line, hit.value, order)

    def blob(self, where: str, path: str, data: bytes, order: int) -> None:
        binary = b"\0" in data[:8192]
        text = data.decode("latin-1") if binary else data.decode("utf-8", "replace")
        if binary or where in ("worktree", "ref"):
            self.binary += binary and where != "worktree"
            for hit in self.det.scan(text, binary=binary):
                self.add(hit.rule, where, path, hit.line, hit.value, order)
            return
        # History text: a line this path already had in an earlier version was scanned then, and its
        # findings sit at that earlier commit (first commit wins), so only new lines are scanned. A match
        # can span a newline (`password:` then the value on the next line), so each run of new lines is
        # scanned together with the line before it, and each run on its own.
        lines = text.split("\n")
        fresh = []
        for i, line in enumerate(lines):
            key = hash((path, line))
            if key not in self._lines:
                self._lines.add(key)
                fresh.append(i)
        for start, end in _runs(fresh):
            first = max(start - 1, 0)
            for hit in self.det.scan("\n".join(lines[first : end + 1])):
                self.add(hit.rule, where, path, first + hit.line, hit.value, order)

    def large(self, where: str, path: str, order: int) -> None:
        self.add("scan.large", where, path, 0, path, order)

    def raw_object(self, where: str, data: bytes, order: int, tag: bool) -> None:
        """A raw commit or tag object: each hit is labelled with the header (or message) it sits in."""
        text = data.decode("utf-8", "replace")
        labels = ["@tag"] * (text.count("\n") + 1) if tag else _commit_labels(text)
        for hit in self.det.scan(text):
            self.add(hit.rule, where, labels[min(hit.line, len(labels)) - 1], hit.line, hit.value, order)

    def ref(self, name: str, order: int) -> None:
        for hit in self.det.scan(name):
            self.add(hit.rule, "ref", "@ref", 0, hit.value, order, shown="@ref:" + self.shown(name))

    def results(self) -> list[Finding]:
        """Sorted (history by commit order, then refs, then the working tree), `head` set from the tree."""
        tree = {(f.rule, f.path, f.fp) for f in self.found.values() if f.where == "worktree"}
        out = [
            f if f.where in ("worktree", "ref") or (f.rule, f.path, f.fp) not in tree else _with_head(f)
            for f in self.found.values()
        ]
        return sorted(out, key=lambda f: (f.order, f.path, f.line, f.rule))


def _runs(indexes: list[int]) -> list[tuple[int, int]]:
    """Sorted indexes as (first, last) runs of consecutive values."""
    runs: list[tuple[int, int]] = []
    for i in indexes:
        if runs and runs[-1][1] == i - 1:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    return runs


def _with_head(f: Finding) -> Finding:
    return Finding(f.rule, f.where, f.path, f.shown, f.line, f.fp, f.order, True)


_HEADER_LABELS = {
    "author": "@author",
    "committer": "@committer",
    "mergetag": "@mergetag",
    "gpgsig": "@gpgsig",
    "gpgsig-sha256": "@gpgsig",
}


def _commit_labels(text: str) -> list[str]:
    labels, current, in_header = [], "@header", True
    for line in text.split("\n"):
        if in_header and line == "":
            in_header = False
        if not in_header:
            labels.append("@message")
            continue
        if not line.startswith(" "):
            current = _HEADER_LABELS.get(line.split(" ", 1)[0], "@header")
        labels.append(current)
    return labels


def line(f: Finding, allowed: bool = False) -> str:
    head = "  [head]" if f.head else ""
    return f"{'allowed  ' if allowed else ''}{f.rule}  {f.where}  {f.shown}:{f.line}  fp:{f.fp}{head}"
