"""F186 (protocol v1.9): the invalid observation `subrole` / `in_web` fixtures' expected reasons, for
test_messages (kept here so that file stays under the size limit). Both keys are required on every element;
subrole is a role string or null, in_web a boolean or null."""

SEARCH_EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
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
