"""file-tools (ADR 0079): a `files` call end to end on the rig (armed Live, real gate, real tickets, a fake
client): the read-only stat step, the gate's table outcome (trash, an overwrite and a runnable open ask with a
card naming the count and the folder; the rest just run), the ticketed `input` whose `files` args the gate
bound, the fenced listing and the undo record. Offline: no file is touched."""

import asyncio
from typing import Any

from hc.safety.gate import GateDecision
from hc.session.confirm import ConfirmQueue, ConfirmRequest
from hc.session.live_confirm import Declined
from hc.session.session import Session
from hc.wire.cu import FileFacts, FileItem, FileMove, FileOutcome
from unit.cu.cu_support import FakeCu, play, rig
from unit.session.keys_focus_support import Prompter


def files(n: int = 1, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_files_{n}", "name": "files", "input": data}


def outcome(**kw: Any) -> FileOutcome:
    return FileOutcome(**{"facts": None, "items": None, "more": None, "undo": None, **kw})


def stat(count: int, folder: str = "Downloads", *, overwrite: bool = False, runnable: bool = False) -> Any:
    facts = FileFacts(count=count, folder=folder, overwrite=overwrite, runnable=runnable)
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
                                                           "runnable": False}}]  # fmt: skip
    (result,) = results(run)
    assert (
        not result.is_error and "Contract (signed).pdf (file, 179.9 KB, added 2026-12-23 16:02" in result.text
    )
    assert "(+3 more, older)" in result.text and run.session.tag in result.text  # fenced as file data


def test_trash_stats_first_then_asks_with_the_count_and_the_folder() -> None:
    run = rig(FakeCu((files(action="trash", paths=["~/Downloads/a.dmg", "~/Downloads/b.zip"]),)),
              inputs=[stat(2), ("done", None, outcome(undo=[FileMove(src="/Users/x/Downloads/a.dmg",
                                                       dst="/Users/x/.Trash/a.dmg")]))])  # fmt: skip
    card = Card(run.session)
    asyncio.run(play(run, "clear my downloads", confirm=card))
    stat_args, trash_args = sent_files(run)
    assert stat_args["op"] == "stat" and stat_args["judged"] is None
    assert trash_args == {"op": "trash", "paths": ["~/Downloads/a.dmg", "~/Downloads/b.zip"], "dest": None,
                          "name": None, "window": None,
                          "judged": {"count": 2, "overwrite": False, "runnable": False}}  # fmt: skip
    assert card.asked == 1
    shown = "\n".join(card.prompter.shown)
    assert "Move 2 items from Downloads to the Trash?" in shown and "file trash 2" in shown
    (result,) = results(run)
    assert result.text.startswith("Moved 2 items to the Trash (it can be put back).")
    assert run.session.tag not in shown
    assert run.session.file_undo == [("/Users/x/Downloads/a.dmg", "/Users/x/.Trash/a.dmg")]


def test_a_declined_trash_posts_nothing_after_the_stat() -> None:
    run = rig(FakeCu((files(action="trash", paths=["~/Downloads/a.dmg"]),)), inputs=[stat(1)])
    asyncio.run(play(run, "trash it", confirm=Card(run.session, b"n\n")))
    assert [f["op"] for f in sent_files(run)] == ["stat"]
    (result,) = results(run)
    assert result.is_error and "declined" in result.text


def test_without_a_card_a_trash_is_held_and_never_posted() -> None:
    run = rig(FakeCu((files(action="trash", paths=["~/Downloads/a.dmg"]),)), inputs=[stat(1)])
    asyncio.run(play(run, "trash it"))
    assert [f["op"] for f in sent_files(run)] == ["stat"]
    assert "always_confirm.delete" in {r for rec in run.records() for r in rec.get("rule_ids", [])}


def test_a_move_onto_an_existing_item_asks_and_a_plain_move_just_runs() -> None:
    run = rig(FakeCu((files(action="move", **{"from": "~/Downloads/a.pdf", "to": "~/Documents"}),),
                     (files(2, action="move", **{"from": "~/Downloads/b.pdf", "to": "~/Documents"}),)),
              inputs=[stat(1, overwrite=True), stat(1), ("done", None, outcome())])  # fmt: skip
    asyncio.run(play(run, "file my pdfs"))
    ops = [(f["op"], f["judged"]) for f in sent_files(run)]
    assert ops == [("stat", None), ("stat", None),
                   ("move", {"count": 1, "overwrite": False, "runnable": False})]  # fmt: skip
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
