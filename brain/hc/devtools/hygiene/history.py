"""Every commit, blob, tag and ref reachable in the repo, for `make hygiene` (F174, contract §1.1).

One `git log` lists every blob each commit introduced (merges against every parent, so an evil merge
is seen). A blob is read once and reported at the first commit (oldest in reverse topological order) that
introduced it. Raw commit and tag objects are scanned whole: every header and the message.
"""

import os
from dataclasses import dataclass, field

from hc.devtools.hygiene.gitproc import MAX_BLOB, CatFile, Git
from hc.devtools.hygiene.report import Collector

GITLINK = b"160000"
TREE_MODE = b"40000"
LOG_ARGS = (
    "log",
    "--all",
    "--reverse",
    "--topo-order",
    "--diff-merges=separate",
    "--root",
    "--raw",
    "-z",
    "--no-abbrev",
    "--no-renames",
    "--no-textconv",
    "--no-ext-diff",
    "--no-show-signature",
    "--no-mailmap",
    "--format=%x01%H",
)


@dataclass
class Listing:
    commits: list[str] = field(default_factory=list)
    first: dict[str, tuple[int, str]] = field(default_factory=dict)  # blob id -> (commit index, path)
    paths: dict[str, int] = field(default_factory=dict)  # path -> first commit index
    gitlinks: int = 0


def parse_log(out: bytes) -> Listing:
    """Parse `LOG_ARGS` output: `\\x01<sha>` records, each followed by `:<modes> <ids> <status>` + path."""
    listing, index = Listing(), {}
    tokens, i, current = out.split(b"\0"), 0, -1
    while i < len(tokens):
        token = tokens[i].lstrip(b"\n")
        if token.startswith(b"\x01"):
            sha = token[1:].decode("ascii")
            if sha not in index:
                index[sha] = len(listing.commits)
                listing.commits.append(sha)
            current = index[sha]
            i += 1
        elif token.startswith(b":") and i + 1 < len(tokens):
            fields = token[1:].split(b" ")
            path, i = os.fsdecode(tokens[i + 1]), i + 2
            mode, blob = fields[1], fields[3].decode("ascii")
            if mode == GITLINK:
                listing.gitlinks += 1
            elif blob.strip("0"):
                listing.first.setdefault(blob, (current, path))
                listing.paths.setdefault(path, current)
        else:
            i += 1
    return listing


def list_history(git: Git) -> Listing:
    return parse_log(git.run(LOG_ARGS)[1])


def scan_history(git: Git, check: CatFile, cat: CatFile, coll: Collector, listing: Listing) -> None:
    commits = listing.commits
    for path, order in listing.paths.items():
        coll.path(commits[order][:12], path, order)
    sizes = {oid: size for oid, _, size, _ in check.read_many([*listing.first, *commits])}
    small = []
    for blob, (order, path) in listing.first.items():
        if sizes[blob] > MAX_BLOB:
            coll.large(commits[order][:12], path, order)
        else:
            small.append(blob)
    for blob, _, _, data in cat.read_many(small):
        order, path = listing.first[blob]
        coll.blob(commits[order][:12], path, data, order)
    order_of = {sha: n for n, sha in enumerate(commits)}
    readable = [sha for sha in commits if sizes[sha] <= MAX_BLOB]
    for sha in commits:
        if sizes[sha] > MAX_BLOB:
            coll.large(sha[:12], "@commit", order_of[sha])
    for sha, _, _, data in cat.read_many(readable):
        coll.raw_object(sha[:12], data, order_of[sha], tag=False)


def _headers(data: bytes) -> dict[str, str]:
    head = data.split(b"\n\n", 1)[0].decode("utf-8", "replace")
    pairs = (line.split(" ", 1) for line in head.split("\n") if " " in line and not line.startswith(" "))
    return {k: v for k, v in pairs}


def _tree_entries(data: bytes, raw_len: int) -> list[tuple[bytes, bytes, str]]:
    entries, i = [], 0
    while i < len(data):
        space = data.index(b" ", i)
        nul = data.index(b"\0", space)
        entries.append((data[i:space], data[space + 1 : nul], data[nul + 1 : nul + 1 + raw_len].hex()))
        i = nul + 1 + raw_len
    return entries


@dataclass
class _RefScan:
    check: CatFile
    cat: CatFile
    coll: Collector
    seen: set[str]
    listing: Listing

    def small(self, oid: str, where: str, path: str, order: int) -> bytes | None:
        """The object's bytes, or None (reported as scan.large) when it is over MAX_BLOB."""
        if self.check.one(oid)[1] > MAX_BLOB:
            self.coll.large(where, path, order)
            return None
        return self.cat.one(oid)[2]

    def blob(self, oid: str, where: str, path: str, order: int) -> None:
        data = self.small(oid, where, path, order)
        if data is not None:
            self.coll.blob(where, path, data, order)

    def follow(self, oid: str, kind: str, order: int) -> None:
        where = "ref"
        while kind == "tag" and oid not in self.seen:  # nested tags: each tag object is read and scanned
            self.seen.add(oid)
            data = self.small(oid, oid[:12], "@tag", order)
            if data is None:
                return
            self.coll.raw_object(oid[:12], data, order, tag=True)
            headers = _headers(data)
            where, oid, kind = oid[:12], headers.get("object", ""), headers.get("type", "")
        if oid in self.seen or oid in self.listing.first:
            return
        self.seen.add(oid)
        if kind == "blob":
            self.blob(oid, where, "@tag-blob", order)
        elif kind == "tree":
            self.tree(oid, where, order)

    def tree(self, root: str, where: str, order: int) -> None:
        stack = [(root, "")]
        while stack:
            oid, prefix = stack.pop()
            for mode, name, child in _tree_entries(self.cat.one(oid)[2], len(oid) // 2):
                path = prefix + os.fsdecode(name)
                if mode == GITLINK:
                    self.listing.gitlinks += 1
                elif child in self.seen or child in self.listing.first:
                    continue
                elif mode == TREE_MODE:
                    self.seen.add(child)
                    stack.append((child, path + "/"))
                else:
                    self.seen.add(child)
                    self.coll.path(where, path, order)
                    self.blob(child, where, path, order)


def scan_refs(git: Git, check: CatFile, cat: CatFile, coll: Collector, listing: Listing) -> None:
    """Ref names; annotated (and nested) tags; tags or refs that point at a blob or a tree."""
    out = git.run(["for-each-ref", "--format=%(objectname) %(objecttype) %(refname)"])[1]
    scan = _RefScan(check, cat, coll, set(), listing)
    base = len(listing.commits)
    for n, line in enumerate(out.split(b"\n")):
        if not line:
            continue
        oid, kind, name = line.split(b" ", 2)
        coll.ref(os.fsdecode(name), base + n)
        scan.follow(oid.decode("ascii"), kind.decode("ascii"), base + n)
