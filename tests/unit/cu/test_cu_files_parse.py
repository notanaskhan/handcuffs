"""file-tools (ADR 0079): the `files` custom tool's parse and bounds (hc.cu.files). The brain only checks the
text of a path (the client resolves and confines it, ADR 0079 § 2); a bad input is CuParseError with fixed
text, never the input echoed back."""

from typing import Any

import pytest

from hc.cu.actions import parse
from hc.cu.errors import CuParseError
from hc.cu.files import FileReq
from hc.providers.cu_tools import SCHEMAS

W, H = 1280, 831


def files(**data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": "toolu_files_1", "name": "files", "input": data}


def req(**data: Any) -> FileReq:
    got = parse(files(**data), W, H)
    assert got.name == "files" and got.extra and got.files is not None
    return got.files


def test_the_tool_is_offered_with_a_fixed_strict_schema() -> None:
    (schema,) = [s for s in SCHEMAS if s["name"] == "files"]
    assert schema["strict"] is True
    assert schema["input_schema"]["required"] == ["action"]
    actions = schema["input_schema"]["properties"]["action"]["enum"]
    assert actions == [
        "list",
        "reveal",
        "open",
        "new_folder",
        "move",
        "rename",
        "zip",
        "trash",
        "screenshot",
        "undo",
    ]


@pytest.mark.parametrize(("data", "want"), [
    ({"action": "list", "folder": "~/Downloads"}, FileReq("list", ("~/Downloads",))),
    ({"action": "reveal", "path": "~/Downloads/contract.pdf"},
     FileReq("reveal", ("~/Downloads/contract.pdf",))),
    ({"action": "open", "path": "Documents/notes.txt"}, FileReq("open", ("Documents/notes.txt",))),
    ({"action": "new_folder", "path": "~/Desktop/Taxes 2026"},
     FileReq("new_folder", ("~/Desktop/Taxes 2026",))),
    ({"action": "move", "from": "~/Downloads/a.pdf", "to": "~/Documents"},
     FileReq("move", ("~/Downloads/a.pdf",), dest="~/Documents")),
    ({"action": "rename", "path": "~/Desktop/a.txt", "name": "b.txt"},
     FileReq("rename", ("~/Desktop/a.txt",), name="b.txt")),
    ({"action": "zip", "path": "~/Desktop/Photos"}, FileReq("zip", ("~/Desktop/Photos",))),
    ({"action": "trash", "paths": ["~/Downloads/a.dmg", "~/Downloads/b.zip"]},
     FileReq("trash", ("~/Downloads/a.dmg", "~/Downloads/b.zip"))),
    ({"action": "screenshot"}, FileReq("screenshot", ("~/Desktop",), window="front")),
    ({"action": "screenshot", "to_folder": "~/Pictures", "window": "screen"},
     FileReq("screenshot", ("~/Pictures",), window="screen")),
    ({"action": "list", "folder": "/Users/someone/Downloads"},
     FileReq("list", ("/Users/someone/Downloads",))),
    ({"action": "list", "folder": "~"}, FileReq("list", ("~",))),
])  # fmt: skip
def test_each_action_parses_to_its_request(data: dict[str, Any], want: FileReq) -> None:
    assert req(**data) == want


@pytest.mark.parametrize("path", [
    "", " ", "~/.ssh/id_rsa", "~/Library/Keychains", "Library/Mail", "~/library/x", "~/Downloads/../.zshrc",
    "~/./Downloads", "~root/x", "~/a\nb", "~/a\x00b", "~/a‮b", "x" * 1025, "~/Downloads/.hidden", 42,
    None, "~/a//b/..", "..", "/", "~/LIBRARY",
])  # fmt: skip
def test_hidden_library_parent_and_control_paths_are_refused(path: Any) -> None:
    with pytest.raises(CuParseError) as err:
        parse(files(action="open", path=path), W, H)
    assert str(err.value).startswith("Error:") and "\n" not in str(err.value)


@pytest.mark.parametrize("data", [
    {"action": "delete", "path": "~/a"}, {"action": "list"}, {"action": "move", "from": "~/a"},
    {"action": "rename", "path": "~/a", "name": "x/y"}, {"action": "rename", "path": "~/a", "name": ".env"},
    {"action": "rename", "path": "~/a", "name": ".."}, {"action": "rename", "path": "~/a", "name": "a:b"},
    {"action": "rename", "path": "~/a", "name": "n" * 256}, {"action": "trash", "paths": []},
    {"action": "trash", "paths": ["~/a"] * 101}, {"action": "trash", "path": "~/a"},
    {"action": "trash", "paths": "~/a"}, {"action": "screenshot", "window": "all"},
    {"action": "list", "folder": "~/a", "name": "x"}, {"action": "open", "path": "~/a", "to": "~/b"},
    {"action": "trash", "paths": ["~/a", "~/a"]},
])  # fmt: skip
def test_bad_shapes_are_refused_with_fixed_text(data: dict[str, Any]) -> None:
    with pytest.raises(CuParseError):
        parse(files(**data), W, H)


def test_a_files_call_posts_and_has_no_point() -> None:
    got = parse(files(action="list", folder="~/Downloads"), W, H)
    assert got.posts and got.point is None and got.text is None
