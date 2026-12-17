"""The committed allow-list and the human's local deny list for `make hygiene` (F174, contract §1.7, §1.8).

Errors name a line number only, never the line: a deny-list line is a person's name.
"""

import os
import re
import stat
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from hc.devtools.hygiene.gitproc import HygieneError
from hc.devtools.hygiene.rules import RULES, VALUE_RULES

ALLOW_FILE = ".hygiene-allow"
MAX_LIST = 1024 * 1024
MIN_NAME = 3
_FP = re.compile(r"fp:([0-9a-f]{12})")
_WILD = frozenset("*?[]")


@dataclass(frozen=True)
class AllowEntry:
    rule: str
    glob: str
    fp: str | None

    def matches(self, rule: str, path: str, fp: str) -> bool:
        return rule == self.rule and fnmatchcase(path, self.glob) and (self.fp is None or self.fp == fp)


def _allow_error(n: int, why: str) -> HygieneError:
    return HygieneError(f"{ALLOW_FILE} line {n}: {why}")


def parse_allow(text: str) -> list[AllowEntry]:
    entries = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        body, sep, reason = line.partition("#")
        if not sep or not reason.strip():
            raise _allow_error(n, "a reason after # is required")
        parts = body.split()
        if len(parts) not in (2, 3):
            raise _allow_error(n, "expected <rule> <path-glob> [fp:<12 hex>]  # reason")
        rule, glob = parts[0], parts[1]
        if rule not in RULES:
            raise _allow_error(n, "the rule must be one exact rule id")
        first = glob.split("/", 1)[0]
        if not first or _WILD & set(first):
            raise _allow_error(n, "the first path segment must have no wildcard")
        fp = None
        if len(parts) == 3:
            m = _FP.fullmatch(parts[2])
            if m is None:
                raise _allow_error(n, "fp must be fp: and 12 lowercase hex")
            fp = m.group(1)
        if fp is None and (rule in VALUE_RULES or glob.startswith("@")):
            raise _allow_error(n, "this rule or pseudo-path needs an fp")
        entries.append(AllowEntry(rule, glob, fp))
    return entries


def _read_small(path: str, what: str) -> str:
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_LIST:
            raise HygieneError(f"{what} must be a regular file under 1 MiB")
        with open(path, "rb") as f:
            data = f.read(MAX_LIST + 1)
    except OSError:
        raise HygieneError(f"{what} could not be read") from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise HygieneError(f"{what} is not UTF-8") from None


def load_allow(top: str) -> list[AllowEntry]:
    path = os.path.join(top, ALLOW_FILE)
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise HygieneError(f"{ALLOW_FILE} must not be a symlink")
    except FileNotFoundError:
        return []
    return parse_allow(_read_small(path, ALLOW_FILE))


def parse_deny(text: str) -> list[str]:
    names = []
    for n, raw in enumerate(text.splitlines(), 1):
        name = raw.strip()
        if not name or name.startswith("#"):
            continue
        if len(name) < MIN_NAME:
            raise HygieneError(f"deny list line {n}: a name needs at least {MIN_NAME} characters")
        names.append(name)
    return names


def default_deny() -> tuple[Path, str]:
    """The default deny-list path and how it is printed (never the expanded home directory)."""
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "handcuffs/hygiene-deny.txt", "$XDG_CONFIG_HOME/handcuffs/hygiene-deny.txt"
    return Path.home() / ".config/handcuffs/hygiene-deny.txt", "~/.config/handcuffs/hygiene-deny.txt"


def load_deny(given: str | None, top: str, publishable: set[str]) -> tuple[list[str], str]:
    """(names, note). Refuses a deny list that could be committed: its realpath is inside the repo and
    the file is tracked, or untracked and not ignored."""
    if given is None:
        path, shown = default_deny()
        if not path.exists():
            return [], f"names: skipped (no deny list at {shown})"
    else:
        path = Path(given)
        if not path.exists():
            raise HygieneError("deny list not found")
    real, root = os.path.realpath(path), os.path.realpath(top)
    if os.path.commonpath([real, root]) == root and os.path.relpath(real, root) in publishable:
        raise HygieneError(
            "the deny list is inside the repo and could be committed; keep it outside the repo"
        )
    names = parse_deny(_read_small(str(path), "deny list"))
    return names, f"names: {len(names)} from the deny list"
