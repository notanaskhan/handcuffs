# Browser trial (general-agent.md § 4), 2026-12-25

Run by the coordinator on this Mac, on local test pages (127.0.0.1, no network, no accounts), in throwaway
Chrome profiles (never the human's own profile or tabs). Chrome 159.0.8154.113. Scratch only:
/private/tmp/claude-501/trial (pages, cdp.py, ax.swift).

Pages: a Send button 40 divs deep plus one in an iframe (deep.html), a 12-row list re-rendered every 2 s with
identical "Select" buttons and hover-only trash buttons (list.html), a contenteditable composer with a send
arrow disabled until text (compose.html), a button inside a shadow root (shadow.html).

## (a) macOS AX with AXEnhancedUserInterface (no install)
- Before the flag: no AXWebArea and no AXURL at all (explains the live "empty URL" and "deep button not found").
- After the flag: web area present within ~10 ms on a loaded page; AXURL correct; the deep "Send" found
  (Chrome flattens it to depth 11) and AXPress worked; the iframe's "Inner Send" visible. The set call returns
  -25208 but the flag takes effect (re-read confirms, as Skyfall's code notes).
- Full tree walk of the same ~320–366-node window: 34 ms, 2.4 s and 9.0 s on three runs (1 s per-call AX
  timeout): AX reads on Chrome are unpredictable.
- Only the front tab's page is exposed (no background tabs). The flag is app-wide (it also affects the user's
  other tabs while on).

## (b) AppleScript (not run)
- Not run unattended: the first use pops a macOS Automation prompt on the human's screen. Known: front tab URL
  and title, tab list, open URL; JavaScript only with "Allow JavaScript from Apple Events" (a per-user toggle);
  JS events are untrusted (isTrusted=false), so some sites ignore them.

## (c) Extension (not run)
- Would install into the human's profile; not done unattended. Same CDP capabilities as (d) but in the user's
  own profile with their logins, at the cost of an unpacked install, the "debugging this browser" bar while
  attached, and the debugger-permission warning.

## (d) Own-profile Chrome over --remote-debugging-pipe (CDP)
- URL exact; Accessibility.getFullAXTree in 15 ms; deep, iframe (per-frame tree) and shadow buttons found;
  clicks by backend node id (Input.dispatchMouseEvent at the box centre, trusted input) worked everywhere.
- A background tab (visibilityState "hidden"): Input.insertText (9 ms) and the send click worked.
- Dynamic list: a node from before the re-render fails ("Could not compute box model") instead of clicking
  another row: a built-in stale signal; a fresh lookup clicked the right row.
- Cost: a separate profile has none of the user's logins (Chrome 136+ refuses remote debugging on the default
  profile), so it suits login-free tasks or a profile the user signs into once.

## Recommendation
- Default now: (a), already built (ADR 0082), zero install; use it for the URL, page structure and AXPress on
  the visible tab. Cap AX walks (the per-call timeout and a node budget) because of the multi-second stalls.
- Fast path: (c) the extension, opt-in: CDP speed (~10–15 ms reads and inputs), background tabs, iframes and
  shadow DOM, exact element identity, in the user's own profile. Worth building next as the browser bridge.
- (d) only as a developer/test harness (the live suite's browser scenarios), not for users.
- (b) as a small helper for the tab list and URL where AX is slow, after one Automation prompt.
