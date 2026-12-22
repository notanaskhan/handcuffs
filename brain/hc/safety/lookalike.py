"""Look-alike app names (F192 D4, spec S-3a, ADR 0061; UTS #39 § 4 skeletons over the pinned data).

`skeleton(s) = NFD(map(NFD(s)))`, where `map` replaces each code point found in the pinned confusables data
(hc.safety.confusables) with its prototype. Names are compared in `forms(s)`: the skeleton of `fold(s)`
(NFKC + casefold + collapsed whitespace, hc.core.catalog), and the casefolded skeleton of the uncased text
(F192 evaluator HIGH), each with combining marks (`Mn`, `Me`) dropped (Rev 1 R3), so
"Śafari" with a combining acute still looks like "Safari". The exact tiers never use this form.

A planner name is a look-alike when some reference R has `form(name) == form(R)` but `fold(name) != fold(R)`,
unless `fold(name)` is itself a pinned well-known name or never-name (so "Safari" still opens the real
Safari when an attacker's "\u0405afari" is installed). References: every scrubbed catalog name, every
catalog bundle id and its last component, and the pinned names (hc.safety.launch_rules). An exact
installed name never rescues a look-alike.

The forms of a catalog's references are built once per snapshot, in a 2-entry cache that holds the catalog
object itself and is checked by identity, so a recycled `id()` can never reuse another snapshot's forms
(Rev 1 R8).
"""

import unicodedata
from collections.abc import Iterator

from hc.core.catalog import AppCatalog, fold
from hc.safety import confusables
from hc.safety.launch_rules import LaunchRules

CACHE_SIZE = 2
_MARKS = frozenset({"Mn", "Me"})
Table = dict[str, frozenset[str]]  # form -> the folds that have it
_cache: dict[int, tuple[AppCatalog, Table]] = {}
_pinned: dict[int, tuple[LaunchRules, Table]] = {}


def _key(catalog: object) -> int:
    return id(catalog)


def skeleton(text: str) -> str:
    """UTS #39 skeleton: NFD, then each code point through the pinned mapping, then NFD again."""
    table = confusables.load()
    mapped = "".join(table.get(c, c) for c in unicodedata.normalize("NFD", text))
    return unicodedata.normalize("NFD", mapped)


def _bare(text: str) -> str:
    return "".join(c for c in text if unicodedata.category(c) not in _MARKS)


def form(text: str) -> str:
    """The comparison form: the skeleton of the folded text, combining marks dropped."""
    return _bare(skeleton(fold(text)))


def forms(text: str) -> tuple[str, ...]:
    """Every comparison form of `text`: `form`, and the skeleton taken BEFORE casefolding, then folded.
    Casefolding first loses the capital mappings (Cyrillic/Greek capitals such as U+0422 fold to small
    letters whose prototypes are small capitals, not ASCII), so both are compared; a second form only ever
    adds matches."""
    uncased = " ".join(unicodedata.normalize("NFKC", text).split())
    return tuple(
        dict.fromkeys((form(text), _bare(unicodedata.normalize("NFD", skeleton(uncased).casefold()))))
    )


def _table(texts: Iterator[str]) -> Table:
    out: dict[str, set[str]] = {}
    for text in texts:
        for f in forms(text):
            out.setdefault(f, set()).add(fold(text))
    return {k: frozenset(v) for k, v in out.items()}


def _catalog_texts(catalog: AppCatalog) -> Iterator[str]:
    for app in catalog.apps:
        if app.name is not None:
            yield app.name
        yield app.bundle_id
        yield app.bundle_id.rsplit(".", 1)[-1]


def catalog_table(catalog: AppCatalog) -> Table:
    key = _key(catalog)
    hit = _cache.get(key)
    if hit is not None and hit[0] is catalog:
        return hit[1]
    table = _table(_catalog_texts(catalog))
    _cache.pop(key, None)
    while len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (catalog, table)
    return table


def pinned_table(rules: LaunchRules) -> Table:
    hit = _pinned.get(id(rules))
    if hit is not None and hit[0] is rules:
        return hit[1]
    table = _table(iter(rules.reference_names))
    _pinned.clear()
    _pinned[id(rules)] = (rules, table)
    return table


def is_lookalike(name: str, catalog: AppCatalog, rules: LaunchRules) -> bool:
    """True when `name` looks like a reference it does not fold to (see the module doc)."""
    folded = fold(name)
    if folded in rules.pinned:
        return False
    for mine in forms(name):
        for table in (pinned_table(rules), catalog_table(catalog)):
            if any(other != folded for other in table.get(mine, ())):
                return True
    return False
