"""F062 (protocol v1.8): the invalid `act_result.range` fixtures' expected reasons, for test_messages (kept
here so that file stays under the size limit). A range is numbers only, closed, and only on `verified`."""

RANGE_EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
    "act_result--range-missing": (("required", "body"), ("body", "range")),
    "act_result--range-missing-length": (("required", "body/range"), ("body", "range", "length")),
    "act_result--range-negative": (("minimum", "body/range/location"), ("body", "range", "location")),
    "act_result--range-over-int32": (("maximum", "body/range/length"), ("body", "range", "length")),
    "act_result--range-extra-key": (("additionalProperties", "body/range"), ("body", "range", "text")),
    "act_result--range-string": (("type", "body/range/location"), ("body", "range", "location")),
    "act_result--range-on-failed": (("type", "body/range"), ("body",)),
    "act_result--range-on-unverifiable": (("type", "body/range"), ("body",)),
    "act_result--range-on-refused": (("type", "body/range"), ("body",)),
    # pointer-click (v1.13): the click-ladder rung, closed, required (null when none), never on refused
    "act_result--via-missing": (("required", "body"), ("body", "via")),
    "act_result--via-unknown": (("anyOf", "body/via"), ("body", "via")),
    "act_result--via-on-refused": (("type", "body/via"), ("body",)),
}
