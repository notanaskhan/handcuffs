"""fix-actions (launch test 2026-12-26: "undo that" after a rename said "I don't have a record of the last
action"): `files undo` takes back the newest recorded file change through the same gated, ticketed path, and
only on the very item Housefly moved or made (security review: its dev:inode)."""

import asyncio
from typing import Any

from hc.cu import files_undo
from hc.cu.files import FileReq
from hc.cu.files_change import Change
from hc.wire.cu import FileMove
from unit.cu.cu_support import FakeCu, play, rig
from unit.cu.test_cu_files import files, item, outcome, results, sent_files, stat

UNDO = files(9, action="undo")
HOME = "/Users/x/HouseflyTest"
DRAFT = item("report-draft.txt", folder="HouseflyTest").model_copy(
    update={"path": f"{HOME}/report-draft.txt"}
)
RENAMED = DRAFT.model_copy(update={"path": f"{HOME}/report-final.txt", "name": "report-final.txt"})
RENAME = Change("rename", ((f"{HOME}/report-draft.txt", f"{HOME}/report-final.txt"),), items=(DRAFT,))


def undo_run(change: Change | None, inputs: list[Any]) -> Any:
    run = rig(FakeCu((UNDO,), "ok"), inputs=inputs)
    if change is not None:
        run.session.file_undo.append(change)
    asyncio.run(play(run, "undo that"))
    return run


def test_a_rename_is_renamed_back_and_leaves_the_record() -> None:
    back = FileMove(src=f"{HOME}/report-final.txt", dst=f"{HOME}/report-draft.txt")
    run = undo_run(RENAME, [stat(1, "HouseflyTest", items=[RENAMED]), ("done", None, outcome(undo=[back]))])
    stat_args, rename = sent_files(run)
    assert stat_args["op"] == "stat" and stat_args["purpose"] == "rename"
    assert rename["op"] == "rename" and rename["paths"] == [f"{HOME}/report-final.txt"]
    assert rename["name"] == "report-draft.txt"
    (result,) = results(run)
    assert result.text.startswith("Undone") and run.session.file_undo == []  # never recorded itself


def test_a_rename_is_not_undone_when_another_file_now_has_that_name() -> None:
    other = RENAMED.model_copy(update={"id": "1:999999999"})
    run = undo_run(RENAME, [stat(1, "HouseflyTest", items=[other])])
    assert [f["op"] for f in sent_files(run)] == ["stat"]  # nothing renamed
    (result,) = results(run)
    assert result.is_error and "has changed" in result.text and run.session.file_undo == [RENAME]


def test_a_rename_records_the_moved_items_identity() -> None:
    call = files(action="rename", path="~/HouseflyTest/report-draft.txt", name="report-final.txt")
    done = ("done", None, outcome(undo=[FileMove(src=DRAFT.path, dst=RENAMED.path)]))
    run = rig(FakeCu((call,), "ok"), inputs=[stat(1, "HouseflyTest", items=[DRAFT]), done])
    asyncio.run(play(run, "rename it"))
    assert run.session.file_undo == [RENAME]


def test_a_trash_is_put_back_with_the_trashed_items_identity() -> None:
    a, b = item("a.dmg"), item("b.zip")
    change = Change("trash", ((a.path, "/Users/x/.Trash/a.dmg"), (b.path, "/Users/x/.Trash/b 2.zip")),
                    items=(a, b))  # fmt: skip
    run = undo_run(change, [("done", None, outcome()), ("done", None, outcome())])
    backs = sent_files(run)
    assert [b["op"] for b in backs] == ["put_back", "put_back"]  # no stat: only what was recorded
    assert [(x["paths"], x["dest"]) for x in backs] == [(["/Users/x/.Trash/b 2.zip"], b.path),
                                                        (["/Users/x/.Trash/a.dmg"], a.path)]  # fmt: skip
    judged = backs[0]["judged"]["items"]
    assert len(judged) == 1 and judged[0]["id"] == b.id and judged[0]["path"] == "/Users/x/.Trash/b 2.zip"
    assert run.session.file_undo == []


def test_a_trash_without_identities_is_not_put_back() -> None:
    change = Change("trash", (("/Users/x/Downloads/a.dmg", "/Users/x/.Trash/a.dmg"),))
    assert files_undo.inverse(change) is None


def test_a_move_over_an_item_moves_back_and_leaves_the_replaced_one_in_the_trash() -> None:
    moved = item("a.txt", folder="HouseflyTest")
    change = Change("move", ((f"{HOME}/Invoices/a.txt", "/Users/x/.Trash/a.txt"),
                             (f"{HOME}/a.txt", f"{HOME}/Invoices/a.txt")), items=(None, moved))  # fmt: skip
    plan = files_undo.inverse(change)
    assert plan is not None
    steps, left = plan
    assert [s.req for s in steps] == [FileReq("move", (f"{HOME}/Invoices/a.txt",), dest=f"{HOME}/a.txt")]
    assert steps[0].expect == moved.id and left


def test_a_new_folder_is_trashed_only_while_empty() -> None:
    change = Change("new_folder", ((None, f"{HOME}/Invoices"),))
    empty = [item("Invoices", "folder", 0, folder="HouseflyTest")]
    run = undo_run(change, [stat(1, "HouseflyTest", items=empty), ("done", None, outcome())])
    assert [f["op"] for f in sent_files(run)] == ["stat", "trash"]
    assert run.session.file_undo == []
    full = [item("Invoices", "folder", 2, folder="HouseflyTest")]
    kept = undo_run(change, [stat(1, "HouseflyTest", items=full)])
    assert [f["op"] for f in sent_files(kept)] == ["stat"]  # nothing trashed
    (result,) = results(kept)
    assert result.is_error and "has changed" in result.text and kept.session.file_undo == [change]


def test_a_zip_is_trashed_only_while_it_is_the_same_file() -> None:
    made = item("Invoices.zip", folder="HouseflyTest")
    change = Change("zip", ((None, f"{HOME}/Invoices.zip"),), made=made.id)
    other = made.model_copy(update={"id": "1:999999999"})
    kept = undo_run(change, [stat(1, "HouseflyTest", items=[other])])
    assert [f["op"] for f in sent_files(kept)] == ["stat"] and kept.session.file_undo == [change]
    run = undo_run(change, [stat(1, "HouseflyTest", items=[made]), ("done", None, outcome())])
    assert [f["op"] for f in sent_files(run)] == ["stat", "trash"]
    assert files_undo.inverse(Change("zip", ((None, f"{HOME}/x.zip"),))) is None  # no identity: never


def test_a_zip_records_the_new_files_id() -> None:
    made = item("Invoices.zip", folder="HouseflyTest")
    run = rig(FakeCu((files(action="zip", path="~/HouseflyTest/Invoices"),), "ok"),
              inputs=[("done", None, outcome(undo=[FileMove(src=None, dst=f"{HOME}/Invoices.zip")])),
                      stat(1, "HouseflyTest", items=[made])])  # fmt: skip
    asyncio.run(play(run, "zip the Invoices folder"))
    assert [f["op"] for f in sent_files(run)] == ["zip", "stat"]
    (change,) = run.session.file_undo
    assert change.op == "zip" and change.made == made.id


def test_nothing_recorded_says_so() -> None:
    run = undo_run(None, [])
    assert sent_files(run) == []
    (result,) = results(run)
    assert result.text == files_undo.NOTHING


def test_a_screenshot_is_not_taken_back() -> None:
    assert files_undo.inverse(Change("screenshot", ((None, "/Users/x/Desktop/Shot.png"),))) is None
