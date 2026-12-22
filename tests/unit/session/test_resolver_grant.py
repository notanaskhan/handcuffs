"""F137 section 2.3 and Rev 2 items 7, 9 and 11: the resolver fills TargetInfo.context and grant_view()."""

import pytest

from hc.core.action import Verb
from hc.observe.table import ElementTable, Row
from hc.safety.grant import check
from hc.session.resolver import ShownResolver
from unit.session.run_support import action

FOCUSED = frozenset({"enabled", "focused"})


def row(ref: str, role: str, label: str | None, container: str | None = "none", **kw: object) -> Row:
    digits = "".join(c for c in ref if c.isdigit())
    return Row(ref, role, label, fingerprint=f"fp_{int(digits):016x}", container=container, **kw)  # type: ignore[arg-type]


def loaded(*rows: Row, shown: frozenset[str] | None = None) -> ShownResolver:
    table = ElementTable(7, "Safari", "Sign in", True, "ok", "ax_rich", rows)
    resolver = ShownResolver()
    resolver.load(table, shown if shown is not None else frozenset(r.ref for r in rows))
    return resolver


@pytest.mark.parametrize("container", ["none", "sheet", "dialog", "popover", None])
def test_context_is_the_rows_container(container: str | None) -> None:
    r = loaded(row("e1", "AXButton", "OK", container, flags=FOCUSED))
    target, focus = r.resolve("e1"), r.focused()
    assert target is not None and target.context == container
    assert focus is not None and focus.context == container


def test_a_cue_page_turns_only_none_rows_into_consent() -> None:
    r = loaded(
        row("e1", "AXStaticText", "Acme wants to access your Google Account"),
        row("e2", "AXButton", "Continue"),
        *(row(f"e{3 + n}", "AXButton", "OK", c) for n, c in enumerate(["sheet", "dialog", "popover", None])),
    )
    assert [r.resolve(f"e{n}").context for n in range(2, 7)] == [  # type: ignore[union-attr]
        "consent", "sheet", "dialog", "popover", None]  # fmt: skip


def test_unreadable_still_fires_for_a_sheet_button_on_a_cue_page() -> None:
    r = loaded(row("e1", "AXStaticText", "Acme wants to access your account"),
               row("e2", "AXButton", "Zezwól", "sheet"))  # fmt: skip
    assert "grant:unreadable" in check(action(Verb.TAP, "e2"), r)


@pytest.mark.parametrize("field", ["label", "value", "near"])
def test_cue_is_read_from_label_value_and_near(field: str) -> None:
    text = "Acme would like to access your camera"
    cue = Row("e1", "AXStaticText", **{field: text}, fingerprint="fp_0000000000000001", container="none")  # type: ignore[arg-type]
    r = loaded(cue, row("e2", "AXButton", "OK"))
    assert r.resolve("e2").context == "consent"  # type: ignore[union-attr]


def test_secure_rows_never_count_as_a_cue() -> None:
    secure = Row("e1", "AXTextField", "wants to access", secure=True, fingerprint="fp_0000000000000001",
                 container="none")  # fmt: skip
    r = loaded(secure, row("e2", "AXButton", "OK"))
    assert r.resolve("e2").context == "none"  # type: ignore[union-attr]
    assert r.grant_view() is False


def test_a_trimmed_cue_row_still_counts() -> None:
    r = loaded(row("e1", "AXStaticText", "Acme wants to access your account"), row("e2", "AXButton", "OK"),
               shown=frozenset({"e2"}))  # fmt: skip
    assert r.resolve("e2").context == "consent"  # type: ignore[union-attr]
    assert r.grant_view() is True


@pytest.mark.parametrize("container", ["sheet", "dialog", "popover"])
def test_grant_view_is_true_for_any_modal_row_even_trimmed(container: str | None) -> None:
    r = loaded(row("e1", "AXButton", "Save"), row("e2", "AXButton", "OK", container), shown=frozenset({"e1"}))
    assert r.grant_view() is True


@pytest.mark.parametrize("container", [None, "weird"])
def test_an_unknown_container_is_a_normal_window(container: str | None) -> None:
    """music-fixes (human 2026-12-22): only a sheet, dialog or popover row makes the view modal."""
    r = loaded(row("e1", "AXButton", "Save"), row("e2", "AXButton", "OK", container), shown=frozenset({"e1"}))
    assert r.grant_view() is False


def test_grant_view_is_false_for_a_plain_standard_window_and_true_when_nothing_is_loaded() -> None:
    assert loaded(row("e1", "AXButton", "Save")).grant_view() is False
    assert ShownResolver().grant_view() is True


@pytest.mark.parametrize("text", ["Acme möchte auf Ihr Google-Konto zugreifen",
                                  "Acme souhaite accéder à votre compte Google"])  # fmt: skip
def test_german_and_french_consent_pages_are_consent(text: str) -> None:
    r = loaded(
        row("e1", "AXStaticText", text), row("e2", "AXButton", "Weiter"), row("e3", "AXButton", "Continuer")
    )
    assert r.resolve("e2").context == "consent"  # type: ignore[union-attr]
    for ref in ("e2", "e3"):
        assert "grant:context:consent" in check(action(Verb.TAP, ref), r)
