"""F186 (protocol v1.9): the invalid observation `subrole` / `in_web` fixtures' expected reasons, for
test_messages (kept here so that file stays under the size limit). Both keys are required on every element;
subrole is a role string or null, in_web a boolean or null."""

SEARCH_EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
    # F137 (v1.1), moved here at the F186 merge to keep test_messages under the size limit: element container.
    "observation--container-missing": (("required", "body/elements/0"), ("body", "elements", 0, "container")),
    "observation--container-null": (
        ("type", "body/elements/0/container"),
        ("body", "elements", 0, "container"),
    ),
    "observation--container-unknown": (
        ("enum", "body/elements/0/container"),
        ("body", "elements", 0, "container"),
    ),
    "observation--subrole-space": (("anyOf", "body/elements/0/subrole"), ("body", "elements", 0, "subrole")),
    "observation--subrole-too-long": (
        ("anyOf", "body/elements/0/subrole"),
        ("body", "elements", 0, "subrole"),
    ),
    "observation--subrole-number": (("anyOf", "body/elements/0/subrole"), ("body", "elements", 0, "subrole")),
    "observation--subrole-missing": (("required", "body/elements/0"), ("body", "elements", 0, "subrole")),
    "observation--in-web-string": (("anyOf", "body/elements/0/in_web"), ("body", "elements", 0, "in_web")),
    "observation--in-web-number": (("anyOf", "body/elements/0/in_web"), ("body", "elements", 0, "in_web")),
    "observation--in-web-missing": (("required", "body/elements/0"), ("body", "elements", 0, "in_web")),
    # Rev 3: the row's root window has a default button (true), none (false) or unknown (null).
    "observation--window-default-button-string": (
        ("anyOf", "body/elements/0/window_default_button"),
        ("body", "elements", 0, "window_default_button"),
    ),
    "observation--window-default-button-missing": (
        ("required", "body/elements/0"),
        ("body", "elements", 0, "window_default_button"),
    ),
}
# return-smart (protocol v1.13, ADR 0071): the three Return-structure facts, each a boolean or null, required.
_FACTS = (("in_search", "in-search"), ("in_toolbar", "in-toolbar"), ("autocomplete", "autocomplete"))
for _key, _slug in _FACTS:
    SEARCH_EXPECTED[f"observation--{_slug}-string"] = (
        ("anyOf", f"body/elements/0/{_key}"),
        ("body", "elements", 0, _key),
    )
    SEARCH_EXPECTED[f"observation--{_slug}-missing"] = (
        ("required", "body/elements/0"),
        ("body", "elements", 0, _key),
    )
