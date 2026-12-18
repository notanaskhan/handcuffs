"""F185 (protocol v1.9): the invalid `task_cancel` / `task_cancelled` and `task_seq` fixtures' expected
reasons, for test_messages (kept here so that file stays under the size limit). Agent-scoped, closed
values, no text."""

TASK_CANCEL_EXPECTED: dict[str, tuple[tuple[str, str], tuple[str | int, ...]]] = {
    "task_cancel--agt-session": (("not", "agent"), ()),
    "task_cancel--seq-zero": (("minimum", "body/task_seq"), ("body", "task_seq")),
    "task_cancel--seq-missing": (("required", "body"), ("body", "task_seq")),
    "task_cancel--extra-field": (("additionalProperties", "body"), ("body", "text")),
    "task_cancelled--released-negative": (("minimum", "body/released"), ("body", "released")),
    "task_cancelled--hold-unknown": (("enum", "body/hold"), ("body", "hold")),
    "task_cancelled--failed-missing": (("required", "body"), ("body", "failed")),
    "task_cancelled--agt-session": (("not", "agent"), ()),
    "act--task-seq-missing": (("required", "body"), ("body", "task_seq")),
    "act--task-seq-zero": (("minimum", "body/task_seq"), ("body", "task_seq")),
    "act--task-seq-string": (("type", "body/task_seq"), ("body", "task_seq")),
    "bring_forward--task-seq-missing": (("required", "body"), ("body", "task_seq")),
}
