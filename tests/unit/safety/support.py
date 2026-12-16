"""Shared helpers for the F012 intent tests."""

from typing import Any

from hc.core.action import IntentClass
from hc.lang.parser import Command, parse_line
from hc.safety.intent import Classification, TargetInfo, classify

IC = IntentClass
BUTTON, FIELD, AREA = "AXButton", "AXTextField", "AXTextArea"


class Stub:
    def __init__(self, focus: TargetInfo | None = None, **targets: TargetInfo) -> None:
        self.targets, self.focus = targets, focus

    def resolve(self, ref: str) -> TargetInfo | None:
        return self.targets.get(ref)

    def focused(self) -> TargetInfo | None:
        return self.focus


def run(line: str, focus: TargetInfo | None = None, **targets: TargetInfo) -> Classification:
    cmd = parse_line(line, 1)
    assert isinstance(cmd, Command), cmd
    return classify(cmd, Stub(focus, **targets))


def tap(label: str) -> IntentClass:
    return run("tap e1", e1=TargetInfo(BUTTON, label)).intent


class Broken:
    def __init__(self, mode: str) -> None:
        self.mode = mode

    def resolve(self, ref: str) -> Any:
        if self.mode == "raise":
            raise RuntimeError("boom")
        return "not a TargetInfo"

    def focused(self) -> Any:
        return self.resolve("")


class _FakeCommand:
    def __init__(
        self, verb: object, target: str | None = "e1", args: dict[str, object] | None = None
    ) -> None:
        self.verb, self.target, self.args = verb, target, args or {}
