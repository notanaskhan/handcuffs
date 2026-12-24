# Browser bridge (Chrome extension), design

Status: draft 2026-12-25, after the browser trial (docs/spikes/browser-trial-2026-12-25.md) and a check of
the current Chrome docs (developer.chrome.com, read 2026-12-25). Opt-in fast path; the AX route (ADR 0082)
stays the default and the fallback.

## Why
CDP through the extension, in the user's own profile and logins: ~10–15 ms page reads and inputs, background
tabs, iframes (flat sessions, Chrome 125+), shadow DOM, exact element identity (a backend node id that fails
when the node is gone, instead of clicking a neighbour), trusted input (`Input.dispatchMouseEvent`,
`Input.insertText`).

## Pieces
1. **Extension (MV3)**, in-repo `browser/extension/`: permissions `nativeMessaging`, `debugger`, `scripting`,
   host permissions `<all_urls>` (install warnings: "Access the page debugger backend", "Read and change all
   your data on all websites", "Communicate with cooperating native applications"). A fixed `key` in the
   manifest gives a stable id. The service worker keeps one `connectNative` port open (that keeps it alive,
   Chrome 105+), reconnects on `onDisconnect`.
2. **Native host**: a small signed binary in the app bundle (`hc-browser-host`), registered by a per-user host
   manifest at `~/Library/Application Support/Google/Chrome/NativeMessagingHosts/dev.handcuffs.browser.json`
   (and the Edge/Brave/Arc equivalents when present), `allowed_origins` = our one extension id, absolute
   path. It checks the origin argument, then relays framed messages (4-byte length; host→browser ≤ 1 MB) to
   the running hc-client over its local socket. Nothing on stdout but frames.
3. **Client** (`HCClient/Browser*`): a browser route beside the AX and pixel routes; the brain picks it when
   the front app is a bridged browser and the bridge is connected.

## Reading and acting
- **Read** with content scripts (`chrome.scripting.executeScript`, isolated world, `allFrames`): a compact
  snapshot of interactive elements and visible text with refs, the URL and title, the tab list. No infobar.
- **Act** with `chrome.debugger`: attach to the tab only around an action (the "debugging this browser" bar
  shows in every window of the profile while attached; Cancel ends the session → `onDetach canceled_by_user`
  = the user's stop), dispatch the click at the node's current box or `Input.insertText`, detach after a short
  idle (~2 s) so the bar stays brief. Background tabs: attach by tabId, no activation.
- **Identity**: a ref resolves to a backend node id at read time; acting on a removed node fails (stale, no
  neighbour clicked). Same rules as ADR 0082: role + name unchanged, same frame/page origin.

## Safety (unchanged rules, new route)
- Every bridge action is an Action through the one gate (CLAUDE.md hard rule), with the page origin read from
  the tab (not a screenshot) as the site fact, the element's role/name/ancestry as hit facts.
- Never chrome://, Web Store, extension pages, `file://`, password / card / one-time-code fields (the field's
  type and autocomplete attributes are structural facts the gate reads), payment steps; Private (incognito)
  windows: the extension isn't allowed there by default; keep it so.
- The native host only accepts our extension id, and only talks to our client socket (the client checks the
  peer's code signature like the app channel). No remote code: the extension ships fixed code.
- The user's input wins: page input events and the infobar Cancel stop the run.

## Install (preview)
chrome://extensions → Developer mode → Load unpacked → `handcuffs.app/Contents/Resources/browser-extension`
(Chrome 137+ ignores `--load-extension` in branded Chrome, so this is one manual step; onboarding shows it).
Web Store listing later (in-depth review expected for `debugger`).

## Open / to verify live
Brave and Arc host-manifest paths; whether branded Chrome 159 warns about unpacked extensions at startup;
whether any CDP method we use is blocked for extensions; infobar UX while acting.
