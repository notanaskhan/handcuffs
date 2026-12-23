"""chrome-task: a recorded-shape Google Chrome element table for offline runs.

Shapes from the live Chrome 159 walk (tests/fixtures/omnibox/chrome-159.0.8154.113-macos27.2.1.json: the
address bar is an `AXTextField` "Address and search bar", no subrole, not in web, container none) and the
usual Chrome AX tree: back / forward / reload buttons, tabs as `AXRadioButton` (`AXTabButton`), a "New Tab"
button, then the page's `AXWebArea` with its own rows (in_web true). `PAGE_LINKS` filler links make the walk
long enough to be trimmed by the prompt budget, as the real one was (80 rows trimmed, walk truncated).
"""

from typing import Any

from hc.core.refs import AppRef
from hc.wire.codec import Observation
from unit.session.run_support import element, observation

CHROME = AppRef(bundle_id="com.google.Chrome", pid=None, name="Google Chrome")
ADDRESS = "e6"
NEW_TAB = "e5"
YT_SEARCH = "e31"
YT_SEARCH_BUTTON = "e32"
FIRST_RESULT = "e40"
PAGE_LINKS = 300


def native(*, tabs: tuple[str, ...], active: int, address_value: str | None,
           focus: str | None) -> list[dict[str, Any]]:  # fmt: skip
    rows = [
        element("e1", "AXButton", "Back"),
        element("e2", "AXButton", "Forward"),
        element("e3", "AXButton", "Reload"),
    ]
    for i, title in enumerate(tabs):
        flags = ["enabled", "selected"] if i == active else ["enabled"]
        rows.append(element(f"e{20 + i}", "AXRadioButton", title, flags=flags, subrole="AXTabButton"))
    rows.append(element(NEW_TAB, "AXButton", "New Tab"))
    address_flags = ["enabled", "editable", *(["focused"] if focus == ADDRESS else [])]
    rows.append(element(ADDRESS, "AXTextField", "Address and search bar", value=address_value,
                        flags=address_flags))  # fmt: skip
    return rows


def web(title: str, rows: list[dict[str, Any]], *, filler: int = PAGE_LINKS) -> list[dict[str, Any]]:
    area = [element("e30", "AXWebArea", title, in_web=True)]
    links = [element(f"e{1000 + i}", "AXLink", f"Recommended video number {i} with a long title", in_web=True)
             for i in range(filler)]  # fmt: skip
    return area + rows + links


def youtube_rows(*, results: bool, focus: str | None) -> list[dict[str, Any]]:
    search_flags = ["enabled", "editable", *(["focused"] if focus == YT_SEARCH else [])]
    rows = [
        element(
            YT_SEARCH,
            "AXComboBox",
            "Search",
            value="lo-fi music" if results else None,
            flags=search_flags,
            in_web=True,
            autocomplete=True,  # return-smart: YouTube's box is a combobox with aria-autocomplete (ADR 0071)
        ),
        element(YT_SEARCH_BUTTON, "AXButton", "Search", in_web=True),
    ]
    if results:
        rows += [
            element(FIRST_RESULT, "AXLink", "lofi hip hop radio 📚 beats to relax/study to", in_web=True),
            element("e41", "AXLink", "lofi hip hop radio 💤 beats to sleep/chill to", in_web=True),
        ]
    return rows


def chrome_screen(page: str, *, focus: str | None = None, gen: int = 41,
                  typed: str | None = None) -> Observation:  # fmt: skip
    """`page`: `blank` (one tab, Google's new tab page), `new_tab` (a second, empty tab, address bar focused,
    holding `typed`), `youtube` (YouTube's home page) or `results` (YouTube results for lo-fi music)."""
    if page == "blank":
        elements = native(tabs=("Google",), active=0, address_value="google.com", focus=focus)
        elements += web("Google", [element("e31", "AXComboBox", "Search", flags=["enabled", "editable"],
                                           in_web=True)])  # fmt: skip
    elif page == "new_tab":
        elements = native(tabs=("Google", "New Tab"), active=1, address_value=typed, focus=focus or ADDRESS)
        elements += web("New Tab", [], filler=20)
    else:
        title = "YouTube" if page == "youtube" else "lo-fi music - YouTube"
        url = "youtube.com" if page == "youtube" else "youtube.com/results?search_query=lo-fi+music"
        elements = native(tabs=("Google", title), active=1, address_value=url, focus=focus)
        elements += web(title, youtube_rows(results=page == "results", focus=focus))
    app = {"bundle_id": CHROME.bundle_id, "name": CHROME.name, "pid": 4242}
    window = {"frame": {"x": 0, "y": 25, "w": 1440, "h": 875}, "title": elements[3]["label"]}
    return observation(app=app, window=window, elements=elements, truncated=True, gen=gen)
