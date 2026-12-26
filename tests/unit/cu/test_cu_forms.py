"""Forms reflexes (plan § 5 R2.3, protocol v1.28): "tick I agree", "choose economy", "type Dubai in From",
"set the date to 3 January" run on the live map with no planner call, as gated `choose` / `set` map actions; a
date field that ignores typing gets its calendar worked press by press."""

import datetime as dt
from typing import Any

import pytest

from hc.cu import reflex_target
from unit.cu.test_cu_reflex import go, outcome
from unit.engine.maps import MapBuilder

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reflex_target, "today", lambda: dt.date(2026, 12, 26))


def form() -> MapBuilder:
    b = MapBuilder()
    b.element("AXComboBox", "From", 360, 218, 147, 22, group=None, press=False)
    b.element("AXTextField", "Search flights", 360, 150, 300, 22, group=None, press=False)
    b.element("AXPopUpButton", "Cabin", 360, 281, 130, 19, group=None)
    b.element("AXCheckBox", "I agree to the terms", 234, 344, 13, 14, group=None, selected=False)
    b.element("AXRadioButton", "Return trip", 365, 391, 13, 14, group=None, selected=False)
    b.element("AXDateField", "Depart", 360, 452, 125, 22, group=None)
    b.element("AXTextField", "Password", 360, 548, 147, 22, group=None, press=False, sensitive=True)
    return b


def acts(run: Any) -> list[tuple[str, str | None, str | None]]:
    return [(m.body.args.map.kind, m.body.args.map.judged.label, m.body.args.text)
            for m in run.link.of("input") if m.body.member == "map_act"]  # fmt: skip


def done(effect: str = "control") -> tuple[str, None, Any]:
    return ("done", None, outcome("confirmed", effect))


async def test_tick_sets_the_named_checkbox_on() -> None:
    b = form()
    b.element("AXCheckBox", "Flexible dates", 333, 418, 46, 24, group=None, selected=False)
    run, provider = await go("tick flexible dates", b, inputs=[done()])
    assert provider.sent == [] and acts(run) == [("set", "Flexible dates", "on")]
    run, _ = await go("turn flexible dates off", b, inputs=[done("none")])
    assert acts(run) == [("set", "Flexible dates", "off")]
    assert "already" in " ".join(run.out + run.err + run.printed)


async def test_agreeing_to_terms_is_ticked_through_the_gate() -> None:
    run, _ = await go("tick I agree", form(), inputs=[done()])
    # human 2026-12-26: a terms checkbox is ticked without asking (the gate still judges it)
    assert acts(run) == [("set", "I agree to the terms", "on")]


async def test_choose_in_a_named_dropdown_and_a_dropdown_value_alone() -> None:
    run, provider = await go("choose Business from the cabin menu", form(), inputs=[done()])
    assert provider.sent == [] and acts(run) == [("choose", "Cabin", "Business")]
    run, _ = await go("choose economy", form(), inputs=[done()])  # the page's one dropdown
    assert acts(run) == [("choose", "Cabin", "economy")]
    b = form()
    b.element("AXRadioButton", "Economy", 500, 391, 13, 14, group=None)
    run, _ = await go("choose economy", b, inputs=[done()])  # something named so is pressed
    assert acts(run) == [("click", "Economy", None)]


async def test_typing_into_a_field_chooses_a_matching_suggestion_but_a_search_box_is_just_typed() -> None:
    run, _ = await go("type Dubai in From", form(), inputs=[done()])
    assert acts(run) == [("choose", "From", "Dubai")]
    gated = next(m for m in run.link.of("input") if m.body.member == "map_act")
    assert gated.body.args.map.kind == "choose"
    run, _ = await go("type cats in search flights", form(), inputs=[done("text")])
    assert acts(run) == [("type", "Search flights", "cats")]


async def test_a_spoken_date_becomes_iso_for_the_date_field() -> None:
    run, _ = await go("set the date to 3 January", form(), inputs=[done()])
    assert acts(run) == [("choose", "Depart", "2027-01-03")]
    run, _ = await go("set depart to the 30th of December", form(), inputs=[done()])
    assert acts(run) == [("choose", "Depart", "2026-12-30")]


async def test_a_password_field_is_never_a_target() -> None:
    run, _ = await go("type hunter2 in password", form(), turns=())
    assert all(label != "Password" for _, label, _ in acts(run))


def picker(month: str, *, days: int = 31, lead: tuple[int, ...] = (29, 30)) -> MapBuilder:
    b = MapBuilder()
    b.element("AXTextField", "Return date", 360, 483, 147, 22, group=None, press=False)
    b.element("AXButton", "Previous month", 370, 520, 20, 20, group=None)
    b.text(month, 400, 520, 110, 20, group=None)
    b.element("AXButton", "Next month", 520, 520, 20, 20, group=None)
    for n, d in enumerate([*lead, *range(1, days + 1)]):
        b.element("AXButton", str(d), 370 + 32 * (n % 7), 550 + 26 * (n // 7), 30, 22, group=None)
    return b


async def test_a_read_only_date_field_gets_its_calendar_worked() -> None:
    field = picker("December 2026")
    # each `map` answers the next page: the field, the open picker, after "next", the loop's look, the check
    queue = [
        field,
        picker("December 2026"),
        picker("January 2027"),
        picker("January 2027"),
        picker("January 2027"),
    ]
    run, provider = await go("set the return date to 3 January", field, queue=queue, inputs=[
        ("done", None, outcome("no_effect", "none")), done("control"), done("control"),
        done("none")])  # fmt: skip
    assert provider.sent == []
    assert acts(run) == [("choose", "Return date", "2027-01-03"), ("click", "Next month", None),
                         ("click", "3", None), ("choose", "Return date", "2027-01-03")]  # fmt: skip
    # the 3 after the month's 1 (the spill-over 29 and 30 come first): row 0 holds 29, 30, 1, 2, 3
    posted = [m for m in run.link.of("input") if m.body.member == "map_act"]
    pressed_three = posted[2].body.args.map.element_id
    three = next(e for e in picker("January 2027").elements if e.label == "3")
    assert pressed_three == three.id


async def test_a_calendar_whose_arrows_dont_move_it_hands_over() -> None:
    field = picker("December 2026")
    queue = [field, picker("December 2026"), picker("December 2026")]
    run, _ = await go("set the return date to 3 January", field, queue=queue, inputs=[
        ("done", None, outcome("no_effect", "none")), done("control")])  # fmt: skip
    assert acts(run)[:2] == [("choose", "Return date", "2027-01-03"), ("click", "Next month", None)]
    assert ("click", "3", None) not in acts(run)


async def test_a_control_under_the_picker_on_the_headings_row_is_not_an_arrow() -> None:
    from hc.cu import form_dates

    b = MapBuilder()
    form_row = b.group(230, 515, 1068, 24)  # the next field's row, under the open picker
    dialog = b.group(360, 513, 300, 120, role="AXGroup", subrole="AXApplicationDialog")
    strong = b.group(400, 520, 110, 20, parent=dialog)
    b.element("AXTextField", "Return date", 360, 483, 147, 22, group=None, press=False)
    b.element("AXButton", "Previous month", 370, 520, 20, 20, group=dialog)
    b.text("December 2026", 400, 520, 110, 20, group=strong)
    b.element("AXButton", "Next month", 520, 520, 20, 20, group=dialog)
    b.element("AXButton", "Open calendar", 540, 515, 30, 24, group=form_row)  # beneath, further right
    snap = b.body()
    field = snap.elements[0]
    head = form_dates.heading(snap, field)
    assert head is not None and head[:2] == (2026, 12)
    pair = form_dates.arrows(snap, head[2])
    assert pair is not None and (pair[0].label, pair[1].label) == ("Previous month", "Next month")


def listed(*labels: str, role: str = "AXStaticText") -> MapBuilder:
    """The form with a list under From showing `labels`."""
    b = form()
    for n, label in enumerate(labels):
        b.element(role, label, 360, 245 + 30 * n, 220, 28, group=None)
    return b


def shown_list() -> tuple[str, None, Any]:
    return ("done", None, outcome("uncertain", "dialog"))  # the client left the list showing


async def test_a_shown_suggestion_is_pressed_as_its_own_gated_step() -> None:
    b = listed("Dubai World Central (DWC)", "Dubai (DXB)")
    run, provider = await go("type Dubai in From", b, inputs=[shown_list(), done()])
    assert provider.sent == []
    assert acts(run) == [("choose", "From", "Dubai"), ("click", "Dubai World Central (DWC)", None)]
    b = listed("Doha (DOH)", "Dubai")
    run, _ = await go("type Dubai in From", b, inputs=[shown_list(), done()])
    assert acts(run)[1] == ("click", "Dubai", None)  # exact beats reading order


async def test_a_send_button_beside_the_field_is_never_pressed_as_an_option() -> None:
    b = listed("Alice - send now", role="AXButton")
    run, _ = await go("type Alice in From", b, inputs=[shown_list()])
    assert all(label != "Alice - send now" for _, label, _ in acts(run))
    b = listed("Alice - send now")  # option-like, but the gate judges its own words: held, never posted
    run, _ = await go("type Alice in From", b, inputs=[shown_list(), done()])
    assert all(label != "Alice - send now" for _, label, _ in acts(run))
    assert any("Alice - send now" in p and p.startswith("held") for p in run.printed)


async def test_an_uncertain_effectful_option_press_ends_unsure(monkeypatch: pytest.MonkeyPatch) -> None:
    from hc.cu import unchanged

    calls: list[object] = []

    def effectful(decision: object) -> bool:  # the gate judged the option press (not the choose) a send
        calls.append(decision)
        return len(calls) > 1

    monkeypatch.setattr(unchanged, "effectful", effectful)
    b = listed("Dubai (DXB)")
    run, _ = await go(
        "type Dubai in From", b, inputs=[shown_list(), ("done", None, outcome("uncertain", "layout"))]
    )
    assert acts(run)[-1] == ("click", "Dubai (DXB)", None)
    assert unchanged.UNSURE in " ".join(run.out + run.err + run.printed)


async def test_the_planners_choose_and_set_refuse_other_roles() -> None:
    from types import SimpleNamespace

    from hc.cu import map_run

    snap = form().body()
    runner = SimpleNamespace(state=SimpleNamespace(map=snap))
    button = next(e for e in snap.elements if e.role == "AXCheckBox")
    got = await map_run.run(runner, {"id": "t1", "name": "choose", "input": {"element_id": button.id,
                                                                            "value": "x"}}, None)  # fmt: skip
    assert got.is_error and got.text == map_run.NOT_CHOOSABLE
    cabin = next(e for e in snap.elements if e.role == "AXPopUpButton")
    call = {"id": "t2", "name": "set", "input": {"element_id": cabin.id, "on": True}}
    got = await map_run.run(runner, call, None)
    assert got.is_error and got.text == map_run.NOT_SETTABLE


async def test_a_search_box_is_searchy_for_the_planners_choose_too() -> None:
    search = next(e for e in form().body().elements if e.label == "Search flights")
    assert reflex_target.searchy(search)  # map_run's choose types into it plainly


def profile() -> MapBuilder:
    b = MapBuilder()
    b.element("AXTextField", "First name", 360, 218, 147, 22, group=None, press=False)
    b.element("AXTextField", "Last name", 360, 249, 147, 22, group=None, press=False)
    for n, label in enumerate(("Male", "Female", "Other")):
        b.element("AXRadioButton", label, 235 + 70 * n, 301, 13, 14, group=None, near="Gender")
    for n, label in enumerate(("Day", "Month", "Year")):
        b.element("AXPopUpButton", label, 230 + 60 * n, 345, 50, 20, group=None, near="Date of birth")
    return b


FILL = "fill first name Anas, last name Khan, gender male, date of birth 3 January 1990"


async def test_a_form_fill_runs_each_part_in_order_without_the_planner() -> None:
    inputs = [done("text"), done("text"), done(), done(), done(), done()]
    run, provider = await go(FILL, profile(), inputs=inputs)
    assert provider.sent == []
    assert acts(run)[:5] == [("choose", "First name", "Anas"), ("choose", "Last name", "Khan"),
                             ("set", "Male", "on"), ("choose", "Day", "3"),
                             ("choose", "Month", "January")]  # fmt: skip
    assert acts(run)[-1] == ("choose", "Year", "1990")  # a year pick is not money (gate-false-asks)
    assert "Filled first name, last name, gender, date of birth" in " ".join(run.out + run.err + run.printed)
    b = profile()
    b.elements = [e for e in b.elements if e.label != "Year"]
    b.element("AXDateField", "Date of birth", 360, 400, 125, 22, group=None)
    run, _ = await go(FILL, b, inputs=inputs)
    assert acts(run)[-1] == ("choose", "Date of birth", "1990-01-03")
    assert "Filled first name, last name, gender, date of birth" in " ".join(run.out + run.err + run.printed)


async def test_a_form_fill_stops_at_the_first_part_that_fails() -> None:
    nothing = ("done", None, outcome("no_effect", "none"))
    run, _ = await go(FILL, profile(), inputs=[done("text"), nothing])
    assert [a[1] for a in acts(run)] == ["First name", "Last name"]
    said = " ".join(run.out + run.err + run.printed)
    assert "Stopped at last name" in said and "filled first name" in said


async def test_a_year_pick_in_a_calendar_select_runs_without_asking() -> None:
    b = MapBuilder()
    b.element("AXTextField", "Date of birth", 360, 300, 147, 22, group=None, press=False)
    b.element("AXPopUpButton", "Choose month", 380, 330, 90, 20, group=None)
    b.element("AXPopUpButton", "Choose year", 480, 330, 70, 20, group=None)
    nothing = ("done", None, outcome("no_effect", "none"))
    run, _ = await go("fill date of birth 3 January 1990", b, inputs=[nothing, done(), done()])
    # shape d: the calendar's year then month select, each through the real default gate, no ask
    assert acts(run)[1:3] == [("choose", "Choose year", "1990"), ("choose", "Choose month", "January")]
    assert not any("always_confirm.spend" in p for p in run.printed)


async def test_a_month_that_wont_take_its_name_gets_its_number() -> None:
    nothing = ("done", None, outcome("no_effect", "none"))
    run, _ = await go(
        "fill date of birth 3 January 1990", profile(), inputs=[done(), nothing, nothing, done()]
    )
    assert [a[2] for a in acts(run)] == ["3", "January", "Jan", "1", "1990"]


async def test_a_fill_parts_split_by_the_pages_own_field_names() -> None:
    from hc.cu import form_fill

    snap = profile().body()
    assert form_fill.split("first name Anas Maria", snap) == form_fill.Part("first name", "Anas Maria")
    assert form_fill.split("gender: male", snap) == form_fill.Part("gender", "male")
    assert form_fill.split("shoe size 9", snap) is None


@pytest.mark.parametrize(("said", "label"), [
    ("type 4111 1111 1111 1111 in card number", "Card number"),
    ("type 482917 in verification code", "Verification code"),
])  # fmt: skip
async def test_a_spoken_card_or_code_is_never_typed_and_the_user_hears_why(said: str, label: str) -> None:
    from hc.core import withheld

    b = form()
    b.element("AXTextField", label, 360, 600, 147, 22, group=None, press=False)
    run, provider = await go(said, b, inputs=[done("text")])
    assert acts(run) == []  # the gate denied it: nothing typed
    heard = " ".join(run.out + run.err + run.printed)
    assert withheld.REFUSAL in heard
    for c in provider.sent:  # if a model was asked at all, it saw the withheld words only
        assert "4111" not in (c.text or "") and "482917" not in (c.text or "")


async def test_a_declined_picker_press_ends_the_task_and_never_reaches_the_planner() -> None:
    def fares(month: str) -> MapBuilder:  # a fare calendar: each day shows a price (a spend press asks)
        b = picker(month)
        b.elements = [e.model_copy(update={"label": "Sunday, January 3, 2027 $420"}) if e.label == "3" else e
                      for e in b.elements]  # fmt: skip
        return b

    field = fares("January 2027")
    queue = [field, fares("January 2027"), fares("January 2027")]
    run, provider = await go("set the return date to 3 January", field, queue=queue, inputs=[
        ("done", None, outcome("no_effect", "none")), done("control")])  # fmt: skip
    assert provider.sent == []  # a refusal ends the task; the planner never retries it
    assert ("click", "Sunday, January 3, 2027 $420", None) not in acts(run)
    assert run.code != 0 or "Set the date" not in " ".join(run.out + run.err)


async def test_the_planners_choose_presses_the_shown_option_before_the_next_field() -> None:
    """Live 2026-12-26: the planner's `choose` on From left the list showing over To; the next click landed
    on the list. The option is now pressed at once, as its own gated step, and the planner's ids still name
    its own map."""
    from unit.cu.cu_support import FakeCu, play, rig
    from unit.cu.test_cu_map import tool

    b = listed("Dubai World Central (DWC)", "Dubai (DXB)")
    provider = FakeCu((tool("map"),), (tool("choose", element_id=1, value="Dubai (DXB)"),), "done")
    run = rig(provider, inputs=[shown_list(), done()])
    run.link.map_elements, run.link.map_groups, run.link.map_texts = b.elements, b.groups, b.texts
    await play(run)
    assert acts(run) == [("choose", "From", "Dubai (DXB)"), ("click", "Dubai (DXB)", None)]
    said = provider.sent[2].results[0]
    assert not said.is_error and "chose the matching option" in (said.text or "")


def flight() -> MapBuilder:
    b = MapBuilder()
    b.element("AXComboBox", "From", 130, 20, 150, 22, group=None, press=False)
    b.element("AXTextField", "To", 130, 52, 150, 22, group=None, press=False)
    b.element("AXPopUpButton", "Cabin", 130, 84, 130, 19, group=None)
    b.element("AXPopUpButton", "Seat No preference", 130, 116, 130, 19, group=None)
    b.element("AXCheckBox", "I agree to the terms", 20, 148, 13, 14, group=None, selected=False)
    b.element("AXCheckBox", "Return trip", 20, 180, 13, 14, group=None, selected=False)
    b.element("AXTextField", "Return date", 130, 212, 150, 22, group=None, press=False)
    return b


async def test_a_spoken_flight_form_fills_field_by_field() -> None:
    """Live 2026-12-26: "Fill in this flight form: from Dubai DXB to London Heathrow, Business cabin, window
    seat, and tick I agree. Don't search yet." stopped in 153 ms ("flight form" was read as a field)."""
    said = ("Fill in this flight form: from Dubai DXB to London Heathrow, Business cabin, window seat, and "
            "tick I agree. Don't search yet.")  # fmt: skip
    run, provider = await go(said, flight(), inputs=[done("text"), done("text"), done(), done(), done()])
    assert provider.sent == []
    assert acts(run) == [("choose", "From", "Dubai DXB"), ("choose", "To", "London Heathrow"),
                         ("choose", "Cabin", "Business"), ("choose", "Seat No preference", "window"),
                         ("set", "I agree to the terms", "on")]  # fmt: skip


async def test_a_part_is_cut_only_after_a_whole_field_and_its_value() -> None:
    from hc.cu import form_fill

    snap = flight().body()
    assert form_fill.pieces("from Dubai DXB to London Heathrow", snap) == ["from Dubai DXB",
                                                                           "to London Heathrow"]  # fmt: skip
    assert form_fill.pieces("return date to 7 February", snap) == ["return date to 7 February"]
    assert form_fill.split("Business cabin", snap) == form_fill.Part("cabin", "Business")
    assert form_fill.ticked("untick the return trip box") == form_fill.Part("return trip", "no")
    assert form_fill.ticked("cabin Business") is None
