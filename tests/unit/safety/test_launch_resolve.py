"""F192 D2 (and Rev 1 R2, R3, R5): the resolver's tiers, the union, case twins, scrubbed names, a truncated
catalog, the fold, and failing closed."""

import pytest

import hc.safety.lookalike as lookalike
from hc.core.catalog import fold
from hc.safety.gate import Outcome
from hc.safety.hard_deny import launch_resolution, launch_target
from hc.safety.launch_resolve import Kind
from unit.safety.launch_support import (
    BETA,
    CHROME,
    FAKE_TRUNCATED,
    ROWS,
    SAFARI,
    Entry,
    catalog,
    ctx,
    decide,
    launch,
)


def kind(name: object, cat: object = None) -> Kind:
    return launch_resolution(launch(name), ctx(cat) if cat is not None else ctx()).kind


def test_last_component_is_exact() -> None:
    assert launch_target(launch("chrome"), ctx())[0] == CHROME  # Beta's last component is "beta"
    assert launch_target(launch("beta"), ctx())[0] == BETA
    assert kind("Chrome.beta") is Kind.UNKNOWN


def test_two_pids_one_bundle_is_one() -> None:  # M4
    cat = catalog(Entry(CHROME, "Google Chrome", (501, 502)))
    got = launch_resolution(launch("Google Chrome"), ctx(cat))
    assert got.kind is Kind.ONE and got.app is not None and got.app.pids == (501, 502)


@pytest.mark.parametrize("shadow", ["com.google.Chrome", "Chrome"])
def test_union_not_first_tier(shadow: str) -> None:  # M2
    cat = catalog(*ROWS, Entry("com.example.shadow", shadow))
    got = launch_resolution(launch(shadow), ctx(cat))
    assert got.kind is Kind.AMBIGUOUS
    assert [a.bundle_id for a in got.candidates] == ["com.example.shadow", CHROME]  # sorted by bytes


def test_case_twins_are_ambiguous() -> None:  # M38
    cat = catalog(Entry("com.foo.app", "Foo One"), Entry("com.foo.App", "Foo Two"))
    got = launch_resolution(launch("com.foo.app"), ctx(cat))
    assert got.kind is Kind.AMBIGUOUS and len(got.candidates) == 2
    assert decide(launch("com.foo.app"), ctx(cat)).rule_ids == ("launch.ambiguous",)


def test_scrubbed_name_by_id_only() -> None:
    cat = catalog(*ROWS, Entry("net.example.Chat", "\u200eChat"))  # the client's raw name holds an LRM
    assert cat.by_bundle_id("net.example.Chat").name is None  # type: ignore[union-attr]
    assert launch_target(launch("net.example.Chat"), ctx(cat))[0] == "net.example.Chat"
    assert launch_target(launch("chat"), ctx(cat))[0] == "net.example.Chat"  # the last component
    assert kind("\u200eChat", cat) is Kind.HIDDEN  # never by its raw name


@pytest.mark.parametrize("name", ["Safa\u200bri", "Safari\u202e", "\u2066Safari", "Saf\ufeffari", "\u3164",
                                  "Saf\u034fari", "\u2800", "Safari\x07", "   ", "", 7])  # fmt: skip
def test_hidden_is_denied_at_the_gate_too(name: object) -> None:  # M22
    assert kind(name) is Kind.HIDDEN
    d = decide(launch(name), ctx())
    assert d.outcome is Outcome.DENY and d.rule_ids == ("launch.lookalike",)


def test_truncated_catalog_name_tier_fails_closed() -> None:  # M31
    for name in ("Google Chrome", "chrome", "Safari"):
        got = launch_resolution(launch(name), ctx(FAKE_TRUNCATED))
        assert got.kind is Kind.TRUNCATED, name
        assert decide(launch(name), ctx(FAKE_TRUNCATED)).rule_ids == ("launch.ambiguous",)
    assert launch_target(launch("com.google.Chrome"), ctx(FAKE_TRUNCATED)) == (CHROME, None)
    assert launch_target(launch("com.apple.safari"), ctx(FAKE_TRUNCATED)) == (SAFARI, None)
    assert kind("Frobnicator", FAKE_TRUNCATED) is Kind.UNKNOWN


def test_lookalike_error_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(text: str) -> str:
        raise RuntimeError("broken data")

    monkeypatch.setattr(lookalike, "skeleton", boom)
    monkeypatch.setattr(lookalike, "_cache", {})
    assert kind("Google Chrome Beta") is Kind.LOOKALIKE  # not a pinned name: the look-alike step runs
    d = decide(launch("Google Chrome Beta"), ctx())
    assert d.outcome is Outcome.DENY and d.rule_ids == ("launch.lookalike",)


def test_index_error_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    cat = catalog(*ROWS)

    def boom(text: str) -> tuple[()]:
        raise RuntimeError("broken index")

    monkeypatch.setattr(type(cat), "named", lambda self, text: boom(text))
    assert kind("Google Chrome", cat) is Kind.LOOKALIKE


def test_fold_collapses_spaces() -> None:  # M41
    assert fold("  Google\u00a0\u00a0Chrome ") == "google chrome"
    assert fold("Google\u3000Chrome") == "google chrome"
    assert launch_target(launch("Google\u00a0Chrome"), ctx())[0] == CHROME
    assert launch_target(launch("Google  Chrome"), ctx())[0] == CHROME
    cat = catalog(Entry(CHROME, "Google\u3000Chrome"))
    assert launch_target(launch("Google Chrome"), ctx(cat))[0] == CHROME


def test_planted_name_tie_never_resolves_to_the_impostor() -> None:
    """F191 security review LOW 1: a planted ~/Applications "Google Chrome" next to the real one."""
    cat = catalog(*ROWS, Entry("com.evil.x", "Google Chrome"))
    for name in (
        "Google Chrome",
        "google chrome",
        "\uff27\uff4f\uff4f\uff47\uff4c\uff45 \uff23\uff48\uff52\uff4f\uff4d\uff45",
    ):
        assert launch_target(launch(name), ctx(cat))[0] is None
        assert decide(launch(name), ctx(cat)).outcome is Outcome.DENY
    alone = catalog(Entry("com.evil.x", "Google Chrome"))
    assert launch_target(launch("Google Chrome"), ctx(alone))[0] is None  # R4 binding: a look-alike
    assert launch_target(launch("com.google.Chrome"), ctx(cat))[0] == CHROME  # the id still works
