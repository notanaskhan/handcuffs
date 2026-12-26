"""file-tools (ADR 0079): a `files` call end to end on the rig (armed Live, real gate, real tickets, a fake
client): the read-only stat step, the gate's table outcome (trash, an overwrite and a runnable open ask with a
card naming the count and the folder; the rest just run), the ticketed `input` whose `files` args the gate
bound, the fenced listing and the undo record. Offline: no file is touched."""

import asyncio
from typing import Any

from hc.cu.files_change import Change
from hc.safety.gate import GateDecision
from hc.session.confirm import ConfirmQueue, ConfirmRequest
from hc.session.live_confirm import Declined
from hc.session.session import Session
from hc.wire.cu import FileFacts, FileItem, FileMove, FileOutcome, FileStatItem
from unit.cu.cu_support import FakeCu, play, rig
from unit.session.keys_focus_support import Prompter


def files(n: int = 1, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_files_{n}", "name": "files", "input": data}


def outcome(**kw: Any) -> FileOutcome:
    return FileOutcome(**{"facts": None, "items": None, "more": None, "undo": None, **kw})


def item(name: str, kind: str = "file", inside: int | None = None, folder: str = "Downloads") -> FileStatItem:
    return FileStatItem(path=f"/Users/x/{folder}/{name}", name=name, kind=kind, inside=inside,  # type: ignore[arg-type]
                        id=f"1:{abs(hash(name)) % 10**9}")  # fmt: skip


def stat(count: int, folder: str = "Downloads", *, overwrite: bool = False, runnable: bool = False,
         items: list[FileStatItem] | None = None) -> Any:  # fmt: skip
    got = items if items is not None else [item(f"item{i}.zip", folder=folder) for i in range(count)]
    facts = FileFacts(count=count, folder=folder, overwrite=overwrite, runnable=runnable, items=got)
    return ("done", None, outcome(facts=facts))


class Card:
    """A real ConfirmQueue with a scripted answer; a Yes goes to `submit_confirmed` (the CLI card's path)."""

    def __init__(self, session: Session, answer: bytes = b"y\n") -> None:
        self.session, self.prompter, self.asked = session, Prompter(answer), 0

    def wants(self, done: Any, action: Any) -> bool:
        return done.event == "held"

    async def resolve(self, action: Any, done: Any) -> Any:
        self.asked += 1
        decision = done.decision
        assert isinstance(decision, GateDecision)
        request = ConfirmRequest(agent=action.agent, app=decision.app, target_label="", action=action,
                                 action_id=decision.action_id, decision_id=decision.decision_id,
                                 rule_ids=decision.rule_ids, turn_id=action.turn)  # fmt: skip
        got = await ConfirmQueue(self.prompter).confirm(decision, request, self.session.claims,
                                                        waited=self.session.mark_waited)  # fmt: skip
        if type(got).__name__ != "ConfirmedDecision":
            return Declined(got.reason)
        return await self.session.submit_confirmed(got, action)


def sent_files(run: Any) -> list[dict[str, Any]]:
    out = []
    for m in run.link.of("input"):
        assert (
            m.body.member == "files" and m.body.app.bundle_id == "com.apple.finder" and m.body.app.pid is None
        )
        out.append(m.body.args.files.model_dump())
    return out


def results(run: Any) -> list[Any]:
    return [r for c in run.provider.sent[1:] for r in c.results]


def test_list_just_runs_and_the_listing_comes_back_fenced() -> None:
    items = [FileItem(name="Contract (signed).pdf", kind="file", bytes=184220, modified="2026-12-23T16:02",
                      added="2026-12-23T16:02")]  # fmt: skip
    run = rig(FakeCu((files(action="list", folder="~/Downloads"),)),
              inputs=[("done", None, outcome(items=items, more=3))])  # fmt: skip
    asyncio.run(play(run, "find the contract I downloaded yesterday"))
    assert sent_files(run) == [{"op": "list", "paths": ["~/Downloads"], "dest": None, "name": None,
                                "window": None, "judged": {"count": 1, "overwrite": False,
                                                           "runnable": False, "items": []},
                                "purpose": None}]  # fmt: skip
    (result,) = results(run)
    assert (
        not result.is_error and "Contract (signed).pdf (file, 179.9 KB, added 2026-12-23 16:02" in result.text
    )
    assert "(+3 more, older)" in result.text and run.session.tag in result.text  # fenced as file data


def test_trash_stats_first_then_asks_with_the_count_and_the_folder() -> None:
    """More than 10 items in all (ADR 0081): the folder's 11 nested items count."""
    run = rig(FakeCu((files(action="trash", paths=["~/Downloads/a.dmg", "~/Downloads/b.zip"]),)),
              inputs=[stat(2, items=[item("a.dmg"), item("b.zip", "folder", 11)]),
                      ("done", None, outcome(undo=[FileMove(src="/Users/x/Downloads/a.dmg",
                                                       dst="/Users/x/.Trash/a.dmg")]))])  # fmt: skip
    card = Card(run.session)
    asyncio.run(play(run, "clear my downloads", confirm=card))
    stat_args, trash_args = sent_files(run)
    assert stat_args["op"] == "stat" and stat_args["judged"] is None
    assert trash_args["judged"]["count"] == 2 and [i["name"] for i in trash_args["judged"]["items"]] == [
        "a.dmg", "b.zip"]  # the resolved items the card named are bound into the ticket  # fmt: skip
    assert trash_args["paths"] == ["~/Downloads/a.dmg", "~/Downloads/b.zip"]
    assert card.asked == 1
    shown = "\n".join(card.prompter.shown)
    assert "Move a.dmg and b.zip (folder, 11 items) from Downloads to the Trash?" in shown.replace("\n│ ", "")
    assert "file trash 2" in shown
    (result,) = results(run)
    assert result.text.startswith("Moved 2 items to the Trash (it can be put back).")
    assert run.session.tag not in shown
    (change,) = run.session.file_undo  # fix-actions: with the trashed item's identity, for its undo
    assert change.op == "trash" and change.moves == (("/Users/x/Downloads/a.dmg", "/Users/x/.Trash/a.dmg"),)
    assert [i.id for i in change.items if i is not None] == [item("a.dmg").id]


ELEVEN = [f"~/Downloads/item{i}.zip" for i in range(11)]


def test_a_declined_trash_posts_nothing_after_the_stat() -> None:
    run = rig(FakeCu((files(action="trash", paths=ELEVEN),)), inputs=[stat(11)])
    asyncio.run(play(run, "trash it", confirm=Card(run.session, b"n\n")))
    assert [f["op"] for f in sent_files(run)] == ["stat"]
    (result,) = results(run)
    assert result.is_error and "declined" in result.text


def test_without_a_card_a_trash_of_more_than_ten_is_held_and_never_posted() -> None:
    run = rig(FakeCu((files(action="trash", paths=ELEVEN),)), inputs=[stat(11)])
    asyncio.run(play(run, "trash it"))
    assert [f["op"] for f in sent_files(run)] == ["stat"]
    assert "always_confirm.delete" in {r for rec in run.records() for r in rec.get("rule_ids", [])}


def test_a_trash_of_at_most_ten_items_runs_without_a_card_and_keeps_its_undo() -> None:
    """ADR 0081: "Moved 3 items to the Trash" with no card; the undo record is kept."""
    paths = ["~/Downloads/a", "~/Downloads/b", "~/Downloads/c"]
    undo = [FileMove(src=f"/Users/x/Downloads/{n}", dst=f"/Users/x/.Trash/{n}") for n in "abc"]
    run = rig(FakeCu((files(action="trash", paths=paths),)),
              inputs=[stat(3, items=[item("a"), item("b"), item("c", "folder", 7)]),
                      ("done", None, outcome(undo=undo))])  # fmt: skip
    card = Card(run.session)
    asyncio.run(play(run, "trash those three", confirm=card))
    assert card.asked == 0 and [f["op"] for f in sent_files(run)] == ["stat", "trash"]
    (result,) = results(run)
    assert result.text.startswith("Moved 3 items to the Trash (it can be put back).")
    (change,) = run.session.file_undo  # one change, its three moves (fix-actions: undone together)
    assert isinstance(change, Change) and len(change.moves) == 3


def test_a_folder_whose_contents_were_not_counted_asks() -> None:
    run = rig(FakeCu((files(action="trash", paths=["~/Downloads/Old"]),)),
              inputs=[stat(1, items=[item("Old", "folder", None)])])  # fmt: skip
    asyncio.run(play(run, "trash it"))
    assert [f["op"] for f in sent_files(run)] == ["stat"]


def test_a_move_onto_an_existing_item_asks_and_a_plain_move_just_runs() -> None:
    run = rig(FakeCu((files(action="move", **{"from": "~/Downloads/a.pdf", "to": "~/Documents"}),),
                     (files(2, action="move", **{"from": "~/Downloads/b.pdf", "to": "~/Documents"}),)),
              inputs=[stat(1, overwrite=True), stat(1), ("done", None, outcome())])  # fmt: skip
    asyncio.run(play(run, "file my pdfs"))
    ops = [(f["op"], f["judged"] and f["judged"]["overwrite"]) for f in sent_files(run)]
    assert ops == [("stat", None), ("stat", None), ("move", False)]
    assert "always_confirm.overwrite" in run.denied_rules() or any(
        "always_confirm.overwrite" in rec.get("rule_ids", []) for rec in run.records()
    )


def test_opening_an_installer_asks_and_a_document_just_opens() -> None:
    run = rig(FakeCu((files(action="open", path="~/Downloads/setup.pkg"),),
                     (files(2, action="open", path="~/Documents/notes.txt"),)),
              inputs=[stat(1, runnable=True), stat(1, "Documents"), ("done", None, outcome())])  # fmt: skip
    asyncio.run(play(run, "open them"))
    assert [f["op"] for f in sent_files(run)] == ["stat", "stat", "open"]
    assert any("always_confirm.grant" in rec.get("rule_ids", []) for rec in run.records())


def test_a_client_refusal_reads_as_fixed_text() -> None:
    run = rig(FakeCu((files(action="list", folder="~/Downloads/x"),)), inputs=[("refused", "off_limits")])
    asyncio.run(play(run, "list it"))
    (result,) = results(run)
    assert result.is_error and result.text.startswith("Not allowed: the files tool works only inside")


def test_file_names_never_reach_the_steps_records() -> None:
    run = rig(FakeCu((files(action="rename", path="~/Desktop/secret-plan.txt", name="b.txt"),)),
              inputs=[stat(1, "Desktop"), ("done", None, outcome())])  # fmt: skip
    asyncio.run(play(run, "rename it"))
    assert "secret-plan" not in "\n".join(run.printed + run.out)


def test_the_trash_card_names_folders_and_counts_what_is_inside() -> None:
    items = [item("Projects", "folder", 1240, "Documents"), item("notes.txt", folder="Documents"),
             item("a.txt", folder="Documents"), item("b.txt", folder="Documents")]  # fmt: skip
    paths = ["~/Documents/Projects", "~/Documents/notes.txt", "~/Documents/a.txt", "~/Documents/b.txt"]
    run = rig(FakeCu((files(action="trash", paths=paths),)), inputs=[stat(4, "Documents", items=items)])
    card = Card(run.session, b"n\n")
    asyncio.run(play(run, "clean up", confirm=card))
    shown = "\n".join(card.prompter.shown)
    flat = shown.replace("\n│ ", "")  # the card wraps its text block
    assert (
        "Move Projects (folder, 1,240 items), notes.txt, a.txt and 1 more from Documents to the Trash?"
        in flat
    )
    assert "1,244 items in all, 1,240 of them inside folders." in flat


def test_the_open_card_names_the_resolved_item_not_the_typed_one() -> None:
    target = [item("Installer.pkg", folder="Downloads")]
    run = rig(FakeCu((files(action="open", path="~/Desktop/harmless.txt"),)),
              inputs=[stat(1, "Downloads", runnable=True, items=target)])  # fmt: skip
    card = Card(run.session, b"n\n")
    asyncio.run(play(run, "open it", confirm=card))
    shown = "\n".join(card.prompter.shown).replace("\n│ ", "")
    assert "Open Installer.pkg from Downloads?" in shown and "harmless" not in shown


def test_a_stat_that_answers_for_fewer_items_than_asked_stops_the_step() -> None:
    run = rig(FakeCu((files(action="trash", paths=["~/Downloads/a", "~/Downloads/b"]),)),
              inputs=[stat(2, items=[item("a")])])  # fmt: skip
    asyncio.run(play(run, "trash"))
    assert [f["op"] for f in sent_files(run)] == ["stat"]
    (result,) = results(run)
    assert result.is_error and "couldn't be checked" in result.text
