"""sys-controls (ADR 0078): `media` (the system media and volume keys) and `window` (full screen, minimize,
tile, other display) as custom tools beside the toolset, parsed and bounded, gated, ticketed and posted like
every other step. Offline: the FakeCu rig only."""

from typing import Any

import pytest

from hc.core.action import Action, Verb
from hc.core.ids import ActionId
from hc.cu.actions import parse
from hc.cu.errors import CuParseError
from hc.cu.extras import MEDIA_ACTIONS, MEDIA_COMBO, WINDOW_ACTIONS
from hc.cu.labels import label
from hc.providers.cu_tools import SCHEMAS
from hc.safety.cu_body import VERB_OF, CuStep, _agrees
from hc.safety.policy import CU_KINDS, Cell, Kind, Situation, default_policy
from unit.cu.cu_support import FakeCu, facts, play, rig
from unit.cu.test_cu_loop import Apps as NotesAndChrome
from unit.safety.ticket_support import AGENT, NOTES, TURN

W, H = 1280, 831
SHOT = "shot_0123456789abcdef"


class Apps(NotesAndChrome):
    """Notes, Chrome, Safari, a password manager and System Settings are installed."""

    async def current(self) -> Any:
        from hc.core.catalog import AppCatalog
        from hc.core.refs import AppRef

        refs = (AppRef(bundle_id="com.apple.Notes", pid=None, name="Notes"),
                AppRef(bundle_id="com.google.Chrome", pid=None, name="Google Chrome"),
                AppRef(bundle_id="com.apple.Safari", pid=None, name="Safari"),
                AppRef(bundle_id="com.1password.1password", pid=None, name="1Password"),
                AppRef(bundle_id="com.apple.systempreferences", pid=None,
                       name="System Settings"))  # fmt: skip
        return AppCatalog.of_refs(refs)

    refresh = current


def extra(name: str, n: int = 1, **data: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}_{n}", "name": name, "input": data}


# --- parse and bounds -----------------------------------------------------------------------------


@pytest.mark.parametrize("action", MEDIA_ACTIONS)
def test_every_media_action_parses_to_its_one_media_key(action: str) -> None:
    got = parse(extra("media", action=action), W, H)
    assert got.name == "media" and got.extra and got.control == action
    assert got.combos == (MEDIA_COMBO[action],) and got.text is None and got.point is None


def test_media_keys_are_the_apple_keyboard_f_keys() -> None:
    assert MEDIA_COMBO == {"previous": "f7", "play_pause": "f8", "next": "f9", "mute": "f10",
                           "volume_down": "f11", "volume_up": "f12"}  # fmt: skip


@pytest.mark.parametrize("data", [{}, {"action": "louder"}, {"action": "PLAY_PAUSE"}, {"action": 3},
                                  {"action": "mute", "app": "Spotify"},
                                  {"action": "mute", "times": 3}])  # fmt: skip
def test_media_refuses_anything_but_one_known_action(data: dict[str, Any]) -> None:
    with pytest.raises(CuParseError) as err:
        parse(extra("media", **data), W, H)
    assert "louder" not in str(err.value) and "Spotify" not in str(err.value)  # never echoed back


@pytest.mark.parametrize("action", WINDOW_ACTIONS)
def test_every_window_action_parses_with_or_without_an_app(action: str) -> None:
    bare = parse(extra("window", action=action), W, H)
    assert bare.name == "window" and bare.control == action and bare.text is None and bare.combos == ()
    named = parse(extra("window", action=action, app=" Google Chrome "), W, H)
    assert named.text == "Google Chrome"


@pytest.mark.parametrize("data", [{}, {"action": "maximize"}, {"action": "tile_left", "app": ""},
                                  {"action": "tile_left", "app": "x" * 129},
                                  {"action": "tile_left", "app": 7},
                                  {"action": "minimize", "x": 1}])  # fmt: skip
def test_window_refuses_unknown_actions_and_bad_app_names(data: dict[str, Any]) -> None:
    with pytest.raises(CuParseError):
        parse(extra("window", **data), W, H)


def test_the_tools_are_strict_with_closed_enums_and_fixed_text() -> None:
    by_name = {s["name"]: s for s in SCHEMAS}
    media, window = by_name["media"], by_name["window"]
    assert media["strict"] and window["strict"]
    assert media["input_schema"]["properties"]["action"]["enum"] == list(MEDIA_ACTIONS)
    assert window["input_schema"]["properties"]["action"]["enum"] == list(WINDOW_ACTIONS)
    assert media["input_schema"]["required"] == ["action"] and window["input_schema"]["required"] == [
        "action"
    ]


def test_labels_are_fixed_phrases() -> None:
    assert label("Housefly", "media") == "Housefly · Controlling media"
    assert label("Housefly", "window") == "Housefly · Arranging windows"
    assert label("cli", "type") == "Housefly · Typing"  # the built-in profile is shown by the product name


# --- the policy table -----------------------------------------------------------------------------


def test_media_is_a_key_chord_and_window_a_launch_style_app_step() -> None:
    assert VERB_OF["media"] is Verb.KEYS and VERB_OF["window"] is Verb.LAUNCH
    assert CU_KINDS["media"] is Kind.MEDIA_KEY and CU_KINDS["window"] is Kind.WINDOW


def test_window_moves_allow_in_ordinary_apps_and_deny_on_protected_ones() -> None:
    table = default_policy()
    assert table.cell(Kind.WINDOW, Situation.ORDINARY) is Cell.ALLOW
    for row in (
        Situation.PASSWORD_MANAGER,
        Situation.SYSTEM_SECURITY,
        Situation.SELF_APP,
        Situation.LOOKALIKE,
    ):
        assert table.cell(Kind.WINDOW, row) is Cell.DENY, row


# --- the body agrees with the judged action -------------------------------------------------------


def _keys(combo: str, media: str) -> Action:
    return Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.KEYS, turn=TURN, line_no=1,
                  args={"cu": "media", "combo": combo, "media": media})  # fmt: skip


def test_a_media_body_must_name_the_judged_key() -> None:
    action = _keys("f8", "play_pause")
    assert _agrees(CuStep(shot_id=SHOT, member="media", args={"text": "play_pause"}), action)
    for text in ("next", "volume_up", None, ["play_pause"], {"a": 1}):
        assert not _agrees(CuStep(shot_id=SHOT, member="media", args={"text": text}), action)
    assert not _agrees(CuStep(shot_id=SHOT, member="media", args={"text": "next"}), _keys("f8", "next"))


def test_a_window_body_must_name_the_judged_move() -> None:
    action = Action(id=ActionId.new(), agent=AGENT, app=NOTES, verb=Verb.LAUNCH, turn=TURN, line_no=1,
                    args={"cu": "window", "app": "Notes", "window": "tile_left"})  # fmt: skip
    assert _agrees(CuStep(shot_id=SHOT, member="window", args={"text": "tile_left"}), action)
    for text in ("tile_right", "minimize_all", None, 5):
        assert not _agrees(CuStep(shot_id=SHOT, member="window", args={"text": text}), action)


# --- end to end through the gate ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_media_reads_the_focus_and_is_ticketed_to_the_front_app() -> None:
    provider = FakeCu((extra("media", action="play_pause"), extra("media", 2, action="volume_up")), "ok")
    run = await play(rig(provider, hits=[facts("AXButton", "Play")] * 2))
    sent = run.link.of("input")
    assert [(m.body.member, m.body.args.text) for m in sent] == [
        ("media", "play_pause"),
        ("media", "volume_up"),
    ]
    assert all(m.body.app.bundle_id == "com.apple.Safari" and m.body.app.pid == 4242 for m in sent)
    assert all(m.body.args.point is None for m in sent)
    assert [h.body.point for h in run.link.of("hit_test")] == [None, None]  # the focus, as for any key


@pytest.mark.asyncio
async def test_media_on_a_secure_focus_still_runs() -> None:
    """v0.2: a system media key goes to the system, never into the focused field (it can't type a secret)."""
    provider = FakeCu((extra("media", action="mute"),), "stop")
    run = await play(rig(provider, hits=[facts("AXSecureTextField", "Password", secure=True)]))
    assert [m.body.member for m in run.link.of("input")] == ["media"]


@pytest.mark.asyncio
async def test_window_names_an_app_through_the_catalog_with_no_hit_test() -> None:
    provider = FakeCu((extra("window", action="tile_left", app="Google Chrome"),
                       extra("window", 2, action="tile_right", app="Notes")), "Side by side.")  # fmt: skip
    run = rig(provider)
    run.session.apps = Apps()  # type: ignore[assignment]
    await play(run)
    sent = run.link.of("input")
    assert [(m.body.member, m.body.args.text, m.body.app.bundle_id) for m in sent] == [
        ("window", "tile_left", "com.google.Chrome"),
        ("window", "tile_right", "com.apple.Notes"),
    ]
    assert all(m.body.app.pid is None and m.body.args.point is None for m in sent)
    assert run.link.of("hit_test") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["full_screen", "minimize_all", "other_display"])
async def test_window_without_an_app_is_the_front_app(action: str) -> None:
    provider = FakeCu((extra("window", action=action),), "ok")
    run = rig(provider)
    run.session.apps = Apps()  # type: ignore[assignment]
    await play(run)
    (sent,) = run.link.of("input")
    assert sent.body.app.bundle_id == "com.apple.Safari" and sent.body.args.text == action


@pytest.mark.asyncio
@pytest.mark.parametrize("app", ["1Password", "System Settings", "Goog1e Chrome", "handcuffs"])
async def test_window_never_moves_protected_or_look_alike_apps(app: str) -> None:
    provider = FakeCu((extra("window", action="minimize", app=app),), "stop")
    run = rig(provider)
    run.session.apps = Apps()  # type: ignore[assignment]
    await play(run)
    assert run.link.of("input") == []
    assert provider.sent[1].results[0].is_error


@pytest.mark.asyncio
async def test_a_window_app_name_carrying_the_fence_tag_is_refused() -> None:
    run = rig(FakeCu())
    tag = run.session.tag
    run.provider.turns = [(extra("window", action="minimize", app=f"Notes {tag}"),), "stop"]
    run.session.apps = Apps()  # type: ignore[assignment]
    await play(run)
    assert run.link.of("input") == []
    assert "fence_text" in (run.provider.sent[1].results[0].text or "")


@pytest.mark.asyncio
async def test_a_window_step_on_an_app_that_is_not_open_says_launch_it_first() -> None:
    provider = FakeCu((extra("window", action="tile_left", app="Notes"),), "ok")
    run = rig(provider, inputs=[("refused", "not_running")])
    run.session.apps = Apps()  # type: ignore[assignment]
    await play(run)
    assert (provider.sent[1].results[0].text or "").startswith("Error: that app isn't open; launch it first.")


@pytest.mark.asyncio
async def test_a_media_key_with_no_readable_focus_runs() -> None:
    """v0.2: Spotify and other embedded-browser apps often report no focus; a media key never types."""
    provider = FakeCu((extra("media", action="play_pause"),), "ok")
    run = await play(rig(provider, hits=[None]))
    assert [m.body.member for m in run.link.of("input")] == ["media"]
