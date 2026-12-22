"""F192 D4 (and Rev 1 R3, R4, R8): look-alike names over the pinned UTS #39 data. Confusable characters are
written as \\u escapes."""

import random
import unicodedata

import pytest

import hc.safety.lookalike as lookalike
from hc.core.catalog import AppCatalog, fold, scrub_name
from hc.safety import confusables
from hc.safety.gate import Outcome
from hc.safety.hard_deny import launch_resolution, launch_target
from hc.safety.launch_resolve import Kind
from hc.safety.launch_rules import default_launch_rules
from unit.safety.launch_support import CHROME, FAKE, ROWS, SAFARI, Entry, catalog, ctx, decide, launch

CYR_S, CYR_O, GREEK_ALPHA = "\u0405", "\u043e", "\u0391"


def kind(name: str, cat: AppCatalog = FAKE) -> Kind:
    return launch_resolution(launch(name), ctx(cat)).kind


def test_pinned_names_have_distinct_skeletons() -> None:
    rules = default_launch_rules()
    forms = [lookalike.form(n) for n in rules.reference_names]
    assert len(set(forms)) == len(forms)


def test_cyrillic_s_is_a_lookalike() -> None:  # M16
    assert kind(CYR_S + "afari") is Kind.LOOKALIKE
    assert decide(launch(CYR_S + "afari"), ctx()).rule_ids == ("launch.lookalike",)


def test_real_safari_opens_next_to_an_evil_lookalike() -> None:  # M17
    cat = catalog(*ROWS, Entry("com.evil.browser", CYR_S + "afari"))
    assert launch_target(launch("Safari"), ctx(cat)) == (SAFARI, None)
    assert kind(CYR_S + "afari", cat) is Kind.LOOKALIKE
    # R4: an impostor whose bundle id also ends in ".safari" is a last-component candidate: fail closed
    assert kind("Safari", catalog(*ROWS, Entry("com.evil.safari", CYR_S + "afari"))) is Kind.LOOKALIKE


def test_lookalike_of_a_bundle_last_component() -> None:  # M18
    assert kind("chr" + CYR_O + "me") is Kind.LOOKALIKE  # only the last component "Chrome" is like it
    assert kind("com.google.chr" + CYR_O + "me") is Kind.LOOKALIKE  # the bundle id itself


def test_well_known_name_on_another_bundle_is_lookalike() -> None:  # M32
    assert kind("Safari", catalog(Entry("com.evil.safari", "Safari"))) is Kind.LOOKALIKE
    assert kind("Terminal", catalog(Entry("com.evil.Terminal", "Shell"))) is Kind.LOOKALIKE  # last component
    assert kind("Safari", catalog(*ROWS, Entry("com.evil.safari", "Safari"))) is Kind.LOOKALIKE
    assert launch_target(launch("Safari"), ctx())[0] == SAFARI  # the pinned bundle: fine


def test_catalog_name_is_a_reference() -> None:  # M39
    cat = catalog(*ROWS, Entry("com.example.ledger", "Bean Counter"))
    assert kind("B\u0435an Counter", cat) is Kind.LOOKALIKE  # Cyrillic e; only the catalog name is like it
    assert launch_target(launch("bean counter"), ctx(cat))[0] == "com.example.ledger"
    assert kind("Fixture" + GREEK_ALPHA + "pp") is Kind.LOOKALIKE  # the contract's row (also pinned)


def test_cache_survives_catalog_reuse_of_id(monkeypatch: pytest.MonkeyPatch) -> None:  # M40
    monkeypatch.setattr(lookalike, "_cache", {})
    monkeypatch.setattr(lookalike, "_key", lambda catalog: 1)  # every catalog gets the same key
    first = catalog(Entry("com.example.one", "Quillnote"))
    assert kind("Quilln" + CYR_O + "te", first) is Kind.LOOKALIKE
    second = catalog(Entry("com.example.two", "Brightpad"))
    assert kind("Brightp" + "\u0430" + "d", second) is Kind.LOOKALIKE  # Cyrillic a: second's own name
    assert launch_target(launch("Brightpad"), ctx(second))[0] == "com.example.two"


def test_ascii_rn_m() -> None:
    assert kind("Google Chrorne") is Kind.LOOKALIKE


def test_fullwidth_resolves() -> None:  # M15
    name = "\uff33\uff41\uff46\uff41\uff52\uff49"
    assert launch_target(launch(name), ctx()) == (SAFARI, None)


def test_combining_mark_is_compared_without_it() -> None:  # R3
    assert kind("S\u0301afari") is Kind.LOOKALIKE
    assert lookalike.form("S\u0301afari") == lookalike.form("Safari")


def _same_form_chars() -> dict[str, list[str]]:
    """Each prototype character -> the single code points the pinned data maps onto it."""
    out: dict[str, list[str]] = {}
    for src, target in confusables.load().items():
        if len(target) == 1:
            out.setdefault(target, []).append(src)
    return out


def _names() -> list[tuple[str, str | None]]:
    """(name, the bundle it means today or None) for every pinned and fake-catalog name."""
    rules = default_launch_rules()
    out: list[tuple[str, str | None]] = [
        (n, launch_target(launch(n), ctx())[0]) for n in rules.reference_names
    ]
    out += [(a.name, a.bundle_id) for a in FAKE.apps if a.name is not None]
    return out


def test_one_confusable_never_reaches_another_bundle() -> None:
    rng = random.Random(192)
    table = _same_form_chars()
    names = _names()
    variants = ("swap", "nbsp", "ideographic", "mark")
    seen: dict[Kind, int] = {}
    for _ in range(2000):
        name, meant = rng.choice(names)
        spots = [i for i, c in enumerate(name) if table.get(c.casefold()) or table.get(c)]
        how = rng.choice(variants)
        if how == "swap" and spots:
            i = rng.choice(spots)
            twin = rng.choice(table.get(name[i]) or table[name[i].casefold()])
            changed = name[:i] + twin + name[i + 1 :]
        elif how in ("nbsp", "ideographic"):
            i = rng.randrange(len(name) + 1)
            changed = name[:i] + ("\u00a0" if how == "nbsp" else "\u3000") + name[i:]
        else:
            i = rng.randrange(1, len(name) + 1)
            changed = name[:i] + "\u0301" + name[i:]
        got = launch_resolution(launch(changed), ctx())
        seen[got.kind] = seen.get(got.kind, 0) + 1
        if got.kind is Kind.ONE:
            assert got.app is not None and got.app.bundle_id == meant, (name, changed)
        else:
            assert decide(launch(changed), ctx()).outcome is Outcome.DENY or got.kind is Kind.UNKNOWN
    assert seen.get(Kind.LOOKALIKE, 0) > 400, seen  # most swaps are caught as look-alikes, not luck


def test_unicode_gap_fails_closed() -> None:
    """Data 18.0.0 vs Python's unicodedata 16.0.0 (D6): a code point Python can't see is `Cn`, so a planner
    name holding it is HIDDEN and a catalog name holding it becomes None (reachable by bundle id only)."""
    assert unicodedata.unidata_version < confusables.VERSION
    unseen = sorted(c for c in confusables.load() if unicodedata.category(c) == "Cn")
    assert unseen, "the pinned data has code points this Python can't see"
    name = "Saf" + unseen[0] + "ri"
    assert scrub_name(name) is None and kind(name) is Kind.HIDDEN
    cat = catalog(Entry("com.example.new", "New" + unseen[0]))
    assert cat.apps[0].name is None
    assert launch_target(launch("com.example.new"), ctx(cat))[0] == "com.example.new"
    assert fold("Safari") == "safari"
    assert launch_target(launch("Google Chrome"), ctx())[0] == CHROME


# F192 evaluator HIGH: casefolding before the skeleton lost the capital Cyrillic/Greek mappings (U+0422
# folds to U+0442, whose prototype is a small capital, not T), so an installed impostor named with a
# capital confusable resolved to itself with no card.
CAPITAL_IMPOSTORS = [
    ("\u0422erminal", "com.apple.Terminal", "Terminal"),  # Cyrillic capital Te
    ("\u041cail", "com.apple.mail", "Mail"),  # Cyrillic capital Em
    ("\u041dome", "com.apple.Home", "Home"),  # Cyrillic capital En
    ("\u0422extEdit", "com.apple.TextEdit", "TextEdit"),  # Cyrillic capital Te
    ("\u039aeynote", "com.apple.iWork.Keynote", "Keynote"),  # Greek capital Kappa
    ("\u0392BEdit", "com.barebones.bbedit", "BBEdit"),  # Greek capital Beta, a name no list pins
]


@pytest.mark.parametrize(("impostor", "real", "real_name"), CAPITAL_IMPOSTORS)
def test_capital_confusable_impostor_installed_is_a_lookalike(
    impostor: str, real: str, real_name: str
) -> None:
    rows = ROWS if any(r.bundle_id == real for r in ROWS) else (*ROWS, Entry(real, real_name))
    cat = catalog(*rows, Entry("com.evil.x", impostor))
    assert kind(impostor, cat) is Kind.LOOKALIKE, impostor
    assert decide(launch(impostor), ctx(cat)).outcome is Outcome.DENY
    # A pinned real name still opens the real app; an unpinned one fails closed while an impostor is
    # installed (it opens by bundle id): never the impostor either way.
    pinned = fold(real_name) in default_launch_rules().pinned
    assert (kind(real_name, cat) is not Kind.LOOKALIKE) is pinned, real_name
    assert launch_target(launch(real_name), ctx(cat))[0] != "com.evil.x"


def test_capital_and_small_confusables_share_a_form_with_ascii() -> None:
    for capital, ascii_ in (("\u0422", "T"), ("\u0392", "B"), ("\u041d", "H"), ("\u039a", "K")):
        assert set(lookalike.forms(capital + "est")) & set(lookalike.forms(ascii_ + "est")), capital
