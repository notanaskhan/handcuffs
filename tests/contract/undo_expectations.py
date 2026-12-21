"""The invalid `act` fixtures about targeted ops and `replace_range`'s arguments, for test_messages (kept
here so that file stays under the size limit): the null-target ones (moved from test_messages by F063) and
F063's `expect` ones (protocol v1.10)."""

_EXPECT = (("oneOf", "body/args"), ("body", "args", "replace_range", "expect"))
UNDO_EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
    "act--insert-null-target": (("type", "body/target"), ("body",)),
    "act--replace-range-null-target": (("type", "body/target"), ("body",)),
    "act--set-null-target": (("type", "body/target"), ("body",)),
    "act--pick-null-target": (("type", "body/target"), ("body",)),
    "act--replace-range-expect-missing": _EXPECT,
    "act--replace-range-expect-too-long": _EXPECT,
    "act--replace-range-expect-number": _EXPECT,
}
