"""vision-core (protocol v1.15): the invalid `screen` / `hit_test` / `input` (and result) fixtures' expected
reasons, for test_messages (kept here so that file stays under the size limit). Agent-scoped; closed
bodies."""

CU_EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
    "screen--agt-session": (("not", "agent"), ()),
    "screen--unknown-purpose": (("enum", "body/purpose"), ("body", "purpose")),
    "screen_result--refused-no-reason": (("type", "body/reason"), ("body",)),
    "screen_result--image-extra": (("additionalProperties", "body/image"), ("body", "image", "path")),
    "screen_result--controls-26": (("maxItems", "body/context/controls"), ("body", "context", "controls")),
    "hit_test--point-out-of-range": (("maximum", "body/point/x"), ("body", "point", "x")),
    "hit_result--refused-no-reason": (("type", "body/reason"), ("body",)),
    # v1.16 (ADR 0076): the Return structure facts are required (null for unknown) and closed
    "hit_result--in-search-missing": (("required", "body/facts"), ("body", "facts", "in_search")),
    "hit_result--container-unknown": (("enum", "body/facts/container"), ("body", "facts", "container")),
    "input--missing-ticket": (("required", "body"), ("body", "ticket")),
    "input--unknown-member": (("enum", "body/member"), ("body", "member")),
    "input--amount-16": (("maximum", "body/args/amount"), ("body", "args", "amount")),
    "input--bad-mods": (("pattern", "body/args/mods"), ("body", "args", "mods")),
    "input_result--done-with-reason": (("type", "body/reason"), ("body",)),
    "input_result--unknown-reason": (("enum", "body/reason"), ("body", "reason")),
    # v1.20 (ADR 0082): whether the step changed the front window, required (null for unknown)
    "input_result--changed-missing": (("required", "body"), ("body", "changed")),
    "input_result--changed-string": (("type", "body/changed"), ("body", "changed")),
    # v1.24: the stale refusal's closed sub-cause
    "input_result--stale-why-unknown": (("enum", "body/stale_why"), ("body", "stale_why")),
    # v1.18 (ADR 0079): the `files` member's closed args and answer
    "input--files-unknown-op": (("enum", "body/args/files/op"), ("body", "args", "files", "op")),
    "input--files-no-paths": (("minItems", "body/args/files/paths"), ("body", "args", "files", "paths")),
    "input--files-name-slash": (("pattern", "body/args/files/name"), ("body", "args", "files", "name")),
    "input_result--files-unknown-kind": (
        ("enum", "body/files/items/0/kind"),
        ("body", "files", "items", 0, "kind"),
    ),
    # v1.22 (ADR 0085): the `integration` member's closed args and answer
    "input--integration-unknown-op": (
        ("enum", "body/args/integration/op"),
        ("body", "args", "integration", "op"),
    ),
    "input--integration-bad-minute": (
        ("pattern", "body/args/integration/start"),
        ("body", "args", "integration", "start"),
    ),
    "input--integration-title-newline": (
        ("pattern", "body/args/integration/title"),
        ("body", "args", "integration", "title"),
    ),
    "input_result--integration-http-link": (
        ("pattern", "body/integration/events/0/join_link"),
        ("body", "integration", "events", 0, "join_link"),
    ),
    # v1.25 live map
    "input--map-unknown-kind": (("enum", "body/args/map/kind"), ("body", "args", "map", "kind")),
    "input--map-element-zero": (
        ("minimum", "body/args/map/element_id"),
        ("body", "args", "map", "element_id"),
    ),
    "input_result--map-unknown-outcome": (("enum", "body/map/outcome"), ("body", "map", "outcome")),
    "input_result--map-missing": (("required", "body"), ("body", "map")),
    "map--session-agent": (("not", "agent"), ()),
    "map_result--refused-no-reason": (("type", "body/reason"), ("body",)),
    "map_result--label-newline": (("pattern", "body/elements/0/label"), ("body", "elements", 0, "label")),
    "map_result--label-bidi": (("pattern", "body/elements/0/label"), ("body", "elements", 0, "label")),
    "input--map-judged-near-missing": (
        ("required", "body/args/map/judged"),
        ("body", "args", "map", "judged", "near"),
    ),
    "map_result--element-value": (
        ("additionalProperties", "body/elements/0"),
        ("body", "elements", 0, "value"),
    ),
    # v1.26 lists
    "map_result--group-bad-subrole": (
        ("anyOf", "body/groups/2/subrole"),
        ("body", "groups", 2, "subrole"),
    ),
    "map_result--text-group-zero": (("anyOf", "body/texts/0/group"), ("body", "texts", 0, "group")),
    "map_result--text-bidi": (("pattern", "body/texts/0/label"), ("body", "texts", 0, "label")),
    # v1.27 view
    "map_result--view-negative": (("anyOf", "body/view"), ("body", "view", "w")),
    # v1.29 native map
    "map--menus-missing": (("required", "body"), ("body", "menus")),
    "map_result--keys-upper": (("pattern", "body/elements/3/keys"), ("body", "elements", 3, "keys")),
    "map_result--keys-empty-part": (("pattern", "body/elements/3/keys"), ("body", "elements", 3, "keys")),
    "map_result--menu-missing": (("required", "body/elements/3"), ("body", "elements", 3, "menu")),
}
