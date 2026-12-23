"""AppleScript plumbing: quoting, running a script through the Env (on stdin, so ssh passes it unchanged), and
the browser snippets the setup steps and checkers share.

Chrome's `execute javascript` needs View > Developer > Allow JavaScript from Apple Events, which is turned on
only in the VM's test profile (docs/live/README.md, `needs = ["chrome-apple-events-js"]`). Safari's `do
JavaScript` needs Develop > Allow JavaScript from Apple Events likewise."""

from hclive.env import Env, Result

OSASCRIPT = "/usr/bin/osascript"
BROWSERS = {"chrome": "Google Chrome", "safari": "Safari"}
BROWSER_IDS = {"chrome": "com.google.Chrome", "safari": "com.apple.Safari"}


def quote(text: str) -> str:
    """An AppleScript string literal for `text` (backslashes and quotes escaped; no raw newlines)."""
    if any(c in text for c in "\r\n\x00"):
        raise ValueError("AppleScript literals here are single-line")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def run(env: Env, script: str, *, timeout: float = 20) -> Result:
    return env.run([OSASCRIPT, "-"], timeout=timeout, stdin=script.encode("utf-8"))


def browser(name: str) -> str:
    if name not in BROWSERS:
        raise ValueError(f"browser must be one of {sorted(BROWSERS)}")
    return BROWSERS[name]


def js(name: str, source: str) -> str:
    """A script that runs `source` in the front window's active tab and returns its value as text."""
    app = browser(name)
    if name == "chrome":
        return (
            f"tell application {quote(app)} to execute active tab of front window javascript {quote(source)}"
        )
    return f"tell application {quote(app)} to do JavaScript {quote(source)} in current tab of front window"


def url_and_title(name: str) -> str:
    app = browser(name)
    if name == "chrome":
        return (
            f"tell application {quote(app)}\n  set t to active tab of front window\n"
            f"  return (URL of t) & linefeed & (title of t)\nend tell"
        )
    return (
        f"tell application {quote(app)}\n  set t to current tab of front window\n"
        f"  return (URL of t) & linefeed & (name of t)\nend tell"
    )


def tab_count(name: str) -> str:
    return f"tell application {quote(browser(name))} to return count of tabs of front window"
