"""vision-p2 (ADR 0076): the custom tool definitions sent beside the computer use toolset (the direct routes;
their parsing and bounds live in hc.cu.extras). Fixed text: no screen or user data ever goes in here, so the
cached prefix (toolset + these, sorted by name) stays byte-stable.

vision-speed (ADR 0077): `task_done` lets a reply end the task after its last action, saving the extra model
turn (and the settle screenshot) that only said "done". It posts nothing; hc.cu.finish honours it only when
every earlier call of the batch ran.

sys-controls (ADR 0078): `media` (the system media and volume keys) and `window` (full screen, minimize, tile,
other display), each with a closed `action` enum. hc.cu.extras parses against the same lists.

integrations (ADR 0085): `calendar`, `reminders`, `contacts`, the background capability tools
(hc.cu.integrations parses them)."""

from typing import Any

from hc.providers import map_tools


def _object(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "required": required, "properties": props}


_STR = {"type": "string"}
MEDIA = ["play_pause", "next", "previous", "volume_up", "volume_down", "mute"]
WINDOW = ["full_screen", "exit_full_screen", "minimize", "minimize_all", "tile_left", "tile_right",
          "other_display"]  # fmt: skip
SCHEMAS: tuple[dict[str, Any], ...] = (
    {"name": "files", "description": (
        "Work with files and folders in the user's home folder, faster and surer than clicking in Finder. "
        "action: list {folder} (names, kinds, sizes, dates added and modified, newest first: use it to find "
        "a "
        "file, e.g. the contract downloaded yesterday in ~/Downloads); reveal {path} (show it in Finder); "
        "open {path}; new_folder {path}; move {from, to} (to: a folder); rename {path, name}; zip {path} (a "
        ".zip next to it); trash {paths} (to the Trash, undoable; over 10 items the user is asked); "
        "screenshot {to_folder, "
        "window: front or screen} (a picture file of the front window or the whole screen); undo {} (takes "
        "back your newest file change in this session: a rename, move, trash, new folder or zip; use it for "
        "\"undo that\" after a file change). Paths start with "
        "~/ (home). Hidden files, ~/Library and anything outside home are off limits."),
     "strict": True, "input_schema": _object({
         "action": {"type": "string", "enum": ["list", "reveal", "open", "new_folder", "move", "rename",
                                               "zip", "trash", "screenshot", "undo"]},
         "folder": _STR, "path": _STR, "from": _STR, "to": _STR, "name": _STR,
         "paths": {"type": "array", "items": _STR}, "to_folder": _STR,
         "window": {"type": "string", "enum": ["front", "screen"]}}, ["action"])},
    {"name": "calendar", "description": (
        "The user's calendars (every account synced to this Mac), in the background: no window opens. Prefer "
        "it to clicking a calendar app whenever it covers the request, and answer questions from its result. "
        "Times are local, like 2026-12-25T15:00. action: list {range: today, tomorrow or this_week; or start "
        "and end} (events with ids, times, calendar, location, whether others are invited, a join link); "
        "create {title, start, end, calendar?, location?, notes?}; move {event_id, start, end} (keep the "
        "length unless asked); delete {event_id} (one event; for a repeating event, that occurrence only). "
        "It can't invite people: "
        "for invitees use the calendar app on screen. Changing an event others are invited to notifies "
        "them."),
     "strict": True, "input_schema": _object({
         "action": {"type": "string", "enum": ["list", "create", "move", "delete"]},
         "range": {"type": "string", "enum": ["today", "tomorrow", "this_week"]}, "start": _STR, "end": _STR,
         "title": _STR, "calendar": _STR, "location": _STR, "notes": _STR, "event_id": _STR,
         "invitees": {"type": "array", "items": _STR}}, ["action"])},
    {"name": "contacts", "description": (
        "Look up a person in the user's contacts by name (read-only): up to 5 matches with emails and phone "
        "numbers. Use it to find who \"Sam\" is before messaging; when several people match, ask the user "
        "which one with ask_user."),
     "strict": True, "input_schema": _object({"name": _STR}, ["name"])},
    {"name": "launch", "description": "Open or switch to an application on this Mac by its name.",
     "strict": True, "input_schema": _object({"app": _STR}, ["app"])},
    {"name": "open_url", "description": (
        "Open a web address (http or https) directly: the fastest way to reach a page or a search, e.g. "
        "https://www.youtube.com/results?search_query=lo-fi+music. `app` is the browser to use (for example "
        "Safari or Google Chrome); leave it out to use the browser in front."),
     "strict": True, "input_schema": _object({"url": _STR, "app": _STR}, ["url"])},
    {"name": "spotlight", "description": (
        "Open Spotlight and type a query into it (to find a file or a document). Press Return with "
        "the key action afterwards to open the top result."),
     "strict": True, "input_schema": _object({"query": _STR}, ["query"])},
    {"name": "reminders", "description": (
        "The user's reminders (to-dos), in the background: no window opens. Prefer it to clicking a "
        "reminders app. action: list {which: today, overdue or all; list?} (ids, titles, due times); "
        "create {title, due?, list?} (due is a local time like 2026-12-26T09:00); complete {id}."),
     "strict": True, "input_schema": _object({
         "action": {"type": "string", "enum": ["list", "create", "complete"]},
         "which": {"type": "string", "enum": ["today", "overdue", "all"]}, "list": _STR, "title": _STR,
         "due": _STR, "id": _STR}, ["action"])},
    {"name": "space_left", "description": "Switch to the desktop Space on the left.", "strict": True,
     "input_schema": _object({}, [])},
    {"name": "space_right", "description": "Switch to the desktop Space on the right.", "strict": True,
     "input_schema": _object({}, [])},
    {"name": "paste", "description": (
        "Paste text at the current focus (faster and more reliable than type for more than a few characters "
        "in browsers, Electron apps and rich editors). Never into a password field."),
     "strict": True, "input_schema": _object({"text": _STR}, ["text"])},
    {"name": "ask_user", "description": (
        "Ask the user to choose when the task is ambiguous (two people with the same name, several matching "
        "files): the only call in its reply. `question` is one short question; `choices` are up to 4 short "
        "options read from the screen. The task waits for their answer."),
     "strict": True, "input_schema": _object({"question": _STR, "choices": {"type": "array", "items": _STR}},
                                             ["question", "choices"])},
    {"name": "media", "description": (
        "Press a system media or volume key: play_pause, next, previous (track), volume_up, volume_down "
        "(one step each), mute (toggles). It controls whatever is playing (Spotify, Music, a video in the "
        "browser) without clicking its controls."),
     "strict": True, "input_schema": _object({"action": {"type": "string", "enum": MEDIA}}, ["action"])},
    {"name": "window", "description": (
        "Arrange an app's front window: full_screen, exit_full_screen, minimize, tile_left / tile_right (the "
        "left or right half of its screen; two apps side by side = tile_left one, tile_right the other), "
        "other_display (move it to the next screen), or minimize_all (hide every app's windows to show the "
        "desktop). `app` is the app's name; leave it out for the app in front."),
     "strict": True, "input_schema": _object({"action": {"type": "string", "enum": WINDOW}, "app": _STR},
                                             ["action"])},
    {"name": "task_done", "description": (
        "Finish the task in this same reply, without another look: put it last, after the actions, only when "
        "they surely complete the task and the result needs no checking (for example open_url to a search, "
        "launch an app, a media key). `summary` is one short sentence for the user. If an action before it "
        "fails you get the results instead and go on."),
     "strict": True, "input_schema": _object({"summary": _STR}, ["summary"])},
    *map_tools.SCHEMAS,  # v1.25 live map: act by element id
)  # fmt: skip
