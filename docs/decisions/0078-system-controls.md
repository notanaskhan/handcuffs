# 0078 — System controls: `media` and `window` tools

Status: accepted for the slice (builder, 2026-12-24; ship-fast mode, merged on green tests per the human).
Builds on ADR 0073 / 0076 (vision path, direct routes as custom tools). Protocol v1.17 (renumber at merge if
another branch takes 17 first).

## Context

The v0.2 voice scenarios (docs/scenarios.md, tests/live/scenarios `j-volume-*`, `j-mute`, `j-spotify-*`,
`l2-youtube-*`, `a-full-screen`, `a-minimize-everything`, `a-side-by-side`, `a-split-view`, `a-other-screen`)
need system controls that are slow or impossible by clicking pixels: there is no on-screen volume control in most
states, a player's buttons move and hide, and tiling or moving a window by dragging is fragile. Build for the
capability, not the sentence.

## Decisions

1. **Two custom tools beside `computer_toolset_20260801`** (fixed, `strict` definitions in
   `hc.providers.cu_tools`, sorted by name; the cached prefix stays byte-stable), parsed and bounded in
   `hc.cu.extras`; every step goes parse → gate → ticket → client checks → post like the other members.
   - `media {action}`: `play_pause | next | previous | volume_up | volume_down | mute` (closed enum; any other
     input key is refused).
   - `window {action, app?}`: `full_screen | exit_full_screen | minimize | minimize_all | tile_left | tile_right |
     other_display`; `app` ≤ 128 characters, none = the front app. "A and B side by side" is
     `window tile_left A` + `window tile_right B` (the tool description says so).
2. **Gate.** `media` is a `keys` step with the Apple keyboard's F-key for it (F7 previous, F8 play/pause, F9
   next, F10 mute, F11 volume down, F12 volume up), read against the focused element like any key, plus the
   existing `media_key` kind (the table already had the column; its cells are unchanged). `window` is a
   `launch`-verb step on the app it arranges (args `app` = the name, or the front app's bundle id) plus a new
   `window` kind, so hard-deny resolves the name exactly like a launch: look-alikes, ambiguous or unknown names,
   password managers, System Settings / Passwords / Keychain and handcuffs are denied. `docs/policy.md`'s matrix
   is regenerated (`window` column: allow except the password-manager, system-security, self and look-alike rows,
   which deny). The decision binds the action (`args.media` / `args.window`); `hc.safety.cu_body` mints a body
   only when the wire `args.text` is exactly that closed value (and, for media, the F-key the gate judged). A
   `window` body carries the bundle id hard-deny resolved and `pid: null`.
3. **Client.** Media keys are posted as one `NX_SUBTYPE_AUX_CONTROL_BUTTONS` system-defined pair (key down, key
   up) built with `NSEvent.otherEvent(with: .systemDefined, …, subtype: 8, data1: keyType << 16 | state << 8,
   data2: -1)` and posted at the HID tap through `HeldLedger.media` (closed `MediaKey` set; marked with the
   event-source marker so the stop tap never reads it as the user; refused after a stop). Key types are the ones an
   Apple keyboard sends (`NX_KEYTYPE_PLAY` 16, `FAST` 19, `REWIND` 20, `SOUND_UP` 0, `SOUND_DOWN` 1, `MUTE` 7;
   IOKit `ev_keymap.h`, `IOLLEvent.h`, SDK 27.3). The judged app (pid and bundle) must still be in front.
   `window` finds the running regular app with exactly the resolved bundle id (`not_running` otherwise), refuses
   our own and the capture-excluded apps again, refuses a private browsing window, waits for the user's typing
   pause (full screen and minimize can move focus), then writes through Accessibility on that app's focused (else
   main) window: `AXFullScreen` (no public constant; settable on AppKit windows), `kAXMinimizedAttribute` = true,
   or `kAXPositionAttribute` + `kAXSizeAttribute` for the left / right half of the window's display's visible
   frame (`NSScreen.visibleFrame`, flipped to top-left coordinates) or the next display (size kept when it fits).
   `minimize_all` checks the judged front app, then hides (`NSRunningApplication.hide()`, reversible from the
   Dock or ⌘Tab) every regular app except handcuffs and the excluded ones, re-reading the stop latch, Live, the
   task fence and the user's input before each. The one AX write call lives in `HCClient/CuWindowAX.swift`
   (FlagScan pins its four attributes).
4. **Route choices.** Hiding, not per-window AXMinimized, for minimize-all: one documented, reversible call per
   app, no AX walk over every window (the scenario's check accepts hidden apps). AX position/size for tiling, not
   macOS's Window ▸ Move & Resize menu: it works on background apps with no focus change and no localized menu
   names. True Split View (both apps full screen in one Space, `a-split-view`) is not a tool: it has no public API;
   the model can still use the Window menu's "Tile Window to Left of Screen" by clicking.
5. **Protocol v1.17:** `input.member` `media | window`, `input_result.reason` `not_running`; fixtures
   `input--{media,window}`, `input_result--refused-not-running`.

## Gate changes (explicit)

- New kind `window` (policy.toml column; `CU_KINDS["window"]`); the look-alike row denies it. No floor changed,
  no existing cell changed. `media` uses the existing `media_key` column as it was.
- `hc.safety.cu_body`: `VERB_OF` media → keys, window → launch; `OPENS` gains window; body agreement for both.
- `hc.safety.policy_doc.LINE_ACTIONS` gains the window row (render only).

## Not done / open

- A media key is judged against the focus (the table's existing rule): with no readable focus (`no_element`) it
  is denied, on a secure focus denied, on a send / spend / CAPTCHA / payment control per the table. A media key
  never types into the focus; whether `no_element` × `media_key` should allow is for the human (it would need a
  hard-deny allowance like `vision_typing`, outside this slice).
- `window` with no app judges the front app through the catalog: a front app missing from the catalog is
  `launch.unknown`.
- Live checks (VM): the aux-control events reach Spotify / Music / a browser video and the volume HUD
  (FAST/REWIND vs NEXT/PREVIOUS key types for tracks), one volume step ≥ 5 points (`j-volume-up` wants 55 from
  50), `AXFullScreen` on Chrome and Notes, tiling below the menu bar and above the Dock, `other_display` with two
  displays, `minimize_all` against the scenario's visible-window count.

## Docs (checked 2026-12-24)

- https://developer.apple.com/documentation/appkit/nsevent/otherevent(with:location:modifierflags:timestamp:windownumber:context:subtype:data1:data2:)
- https://developer.apple.com/documentation/appkit/nsevent/eventtype/systemdefined
- https://developer.apple.com/documentation/appkit/nsevent/cgevent
- https://developer.apple.com/documentation/coregraphics/cgevent/post(tap:)
- https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
- https://developer.apple.com/documentation/applicationservices/kaxminimizedattribute
- https://developer.apple.com/documentation/applicationservices/kaxpositionattribute,
  https://developer.apple.com/documentation/applicationservices/kaxsizeattribute,
  https://developer.apple.com/documentation/applicationservices/kaxmainwindowattribute,
  https://developer.apple.com/documentation/applicationservices/kaxfullscreenbuttonattribute (the only full-screen
  constant in AXAttributeConstants.h)
- https://developer.apple.com/documentation/appkit/nsrunningapplication/hide(),
  https://developer.apple.com/documentation/appkit/nsrunningapplication/activationpolicy
- https://developer.apple.com/documentation/appkit/nsscreen/visibleframe, https://developer.apple.com/documentation/appkit/nsscreen/frame
