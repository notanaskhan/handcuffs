"""F102 (protocol v1.7): the invalid `listen` / `listen_status` fixtures' expected reasons, for test_messages
(kept here so that file stays under the size limit). Closed enums, ids bound, no free text, no live field."""

LISTEN_EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
    "listen--bad-id": (("pattern", "body/utterance_id"), ("body", "utterance_id")),
    "listen--unknown-op": (("enum", "body/op"), ("body", "op")),
    "listen--agent-scoped": (("const", "agent"), ()),
    "listen--live-field": (("additionalProperties", "body"), ("body", "live")),
    "listen_status--unknown-state": (("enum", "body/state"), ("body", "state")),
    "listen_status--refused-no-reason": (("type", "body/reason"), ("body",)),
    "listen_status--finished-with-reason": (("type", "body/reason"), ("body",)),
    "listen_status--free-text-reason": (("enum", "body/reason"), ("body", "reason")),
    "listen_status--agent-scoped": (("const", "agent"), ()),
    "listen_status--text-field": (("additionalProperties", "body"), ("body", "text")),
    # ADR 0083 (v1.20): the mic's echo mode is a closed value or null, and always present
    "listen_status--echo-unknown": (("enum", "body/echo"), ("body", "echo")),
    "listen_status--echo-missing": (("required", "body"), ("body", "echo")),
}
