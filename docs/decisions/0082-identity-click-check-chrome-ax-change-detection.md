# 0082 Identity pre-post check, Chromium's full accessibility tree, "nothing changed" honesty

Status: accepted, 2026-12-24 (live failures 2026-12-24: most clicks on dynamic web pages refused `stale`;
Chrome AX gave empty AXURL reads and missed deep buttons). Built without a deep review; **items 1 and 2 touch
the security floor (the client's last-line check and an AX write) and need the security review**
(general-agent.md § 10). Extends ADR 0017 (F065 flag lease), 0073/0076 (vision path), protocol v1.20.
Ideas from Skyfall (MIT, read only, never run): relocation with a 20 pt tolerance, waking Chromium with
`AXEnhancedUserInterface`, checking that a live action changed something. No code copied.

## Decision

1. **The pre-post check finds the judged element by identity** (`CuIdentity`, `CuInput+Guard`), replacing the
   exact fingerprint compare (integer frame included) for pointer members and the focus compare for typing and
   keys. Every `hit_test` keeps what it judged by fingerprint (`CuJudged`: pid, owner, the element with its AX
   reference and its `AXWindow`). At post time, polled up to 500 ms:
   - (a) the very AX element (`CFEqual`) is under the point (the hit element or an ancestor) with its role,
     label, page host (v1.19 `site`) and modal container unchanged; a click follows it to its current frame
     centre when it moved ≤ 20 pt and is under that centre;
   - (b) else exactly one element of the same window with the same role, non-empty label, host and container,
     whose frame contains the point or lies within 20 pt of the judged frame, and which is under the point it
     will be posted at; two such candidates refuse at once (ambiguous); nothing by the deadline refuses `stale`.
   - Labels match when equal ignoring case, or when one is the other plus a short suffix (≤ 24 chars, at a word
     boundary) containing no action word (`delete`, `cancel`, `stop`, `all`, ... ): an enabled "Send" that
     became "Send message" matches; "Send" → "Delete" / "Send and delete" / "Reply" → "Reply all" never do.
   - `mouse_move` and `scroll` need no element: only the app under the point and our own windows.
   - Kept: front app / owner pid, our own windows (`ownCover`, also at a moved point), Secure Input and secure
     fields (re-read on the focus actually typed into), a drag's end app; a dialog/sheet now holding the element
     changes its container and refuses. An input whose fingerprint no hit-test of this client judged keeps the
     old exact rule. Drags never follow a moved element.
   - Typing / paste / keys: the focus by (a), or by role + non-empty label + window + host + container (frame
     ignored), polled up to 500 ms.
   - Candidates come from a bounded breadth-first walk of the judged window (`CuTwinSearch`: ≤ 1,500 batched
     reads, 150 ms, subtrees whose non-zero frame misses the region skipped), one
     `AXUIElementCopyMultipleAttributeValues` per element (`RealAXBatchRead`, never the value attribute).
2. **Chromium's full accessibility tree while Atlas works on it** (browser trial option a). `AXAppFlag` makes
   the flag seam one closed enum: Electron's `AXManualAccessibility` (unchanged) and `AXEnhancedUserInterface`
   for Chromium-family browsers (`ChromiumHints`, a hints list mirroring brain/hc/core/data/browsers.json;
   structural detection of Chromium isn't reliable). `CuWebFlag` takes the existing `AXFlagLease` before the
   turn's `screen` context read and every `hit_test` (after the denied-app and private-window checks, which now
   run before any element read): recorded in the crash journal before the write (entries carry
   `"flag":"enhanced"`; old records still read), skipped when it already reads as on (VoiceOver: never ours to
   turn off), read back when Chrome answers with an error, and the first read waits ≤ 3 s for a web area to
   appear and the tree count to settle (100 ms polls). Restored when the agent targets another app, after 30 s
   without a read (the lease's idle tick: the client has no task-end message, so this is "task end"), on every
   stop and exit, and by the next client start after a crash (`AXFlagReplay`, which checks the launch is still
   the same Chromium browser). Off in Private mode, without Accessibility, and with `HC_NO_AX_FLAG=1`.
3. **"Nothing changed" honesty** (protocol v1.20). After a done click, drag, scroll or key, the client compares
   a snapshot of the front window (front pid, focused element identity, window title, count and digest of the
   first 200 elements' role, label, frame and character count) taken right before the post with snapshots every
   80 ms up to 1.5 s: `input_result.changed` is true at the first difference, false when none, null when
   unmeasured or unreadable. A bounded poll, not `AXObserver` (it needs a run loop per target pid; a later
   step). Brain (`hc.cu.unchanged`, loop, calls): after an unchanged last step a trailing `task_done` or a
   deterministic batch end is refused ("Not ended: the screen did not change after the last step ..."), the
   settle look carries "The screen did not change after that step.", and a task that still ends right there
   answers "I <clicked / pressed the key / ...> but nothing changed." (verb FAIL). The flag clears on a later
   changed step, or when a one-step batch's settle screenshot differs.

## Docs (checked 2026-12-24)
- AXUIElementCopyMultipleAttributeValues: https://developer.apple.com/documentation/applicationservices/1462064-axuielementcopymultipleattributevalues
- AXUIElementCopyElementAtPosition: https://developer.apple.com/documentation/applicationservices/1462077-axuielementcopyelementatposition
- AXUIElementSetAttributeValue / CopyAttributeValue: https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue , https://developer.apple.com/documentation/applicationservices/1462085-axuielementcopyattributevalue
- AXValueGetValue: https://developer.apple.com/documentation/applicationservices/1462086-axvaluegetvalue
- `AXEnhancedUserInterface` has no public Apple constant or Chromium doc; Chromium's app class handles it
  (chrome_browser_application_mac.mm). Its effect must be confirmed live.

## Consequences
- Fewer false `stale` refusals on hover effects, loading lists and enabled-state changes; never a different
  role, label class, window or site. Mutation tests in CuIdentityTests / CuIdentityFocusTests pin the floor.
- The first Chromium read of a task can take up to 3 s; Chrome window moves may be less smooth while the flag
  is on (reported by Skyfall).
- An unchanged step costs up to 1.5 s on the client before its answer.
- Needs a live check: Chrome/Edge/Brave flag effect and restore, the identity check on Skyscanner-like result
  lists, an assistant site's send arrow and an email compose Send, and false "nothing changed" on canvas apps.

## Security pass 2026-12-24 (fixed on the branch; tests in CuIdentitySecurityTests, CuIdentityFocusTests,
CuWebFlagTests, tests/unit/cu/test_cu_unchanged.py)
- **HIGH 1** (ancestor rule): the judged element must be the deepest element at the point, or only passive
  elements (`AXStaticText`, `AXImage`, an unlabelled `AXGroup`) sit between; a button, link, menu item, check
  box, pop-up, field or labelled group revealed inside it (a tree still building, hover buttons on a row)
  refuses. The real chain carries each element's role and label.
- **HIGH 2** (twins): a twin must share the judged element's `AXParent` instance (its row, its pane), lie within
  20 pt of the judged frame (containing the point no longer qualifies) and keep the judged nearby label when
  one was read.
- **HIGH 3** (focus): typing's twin must share the parent instance; `key` / `hold_key` take the very element
  only.
- **HIGH 4** (labels): one direction only, the judged label plus one word from `message, email, reply,
  comment, chat`; never losing a word, no digits, currency, prices, audiences or other-language suffixes.
- **MEDIUM**: the change snapshot is read before the target check, bounded at 150 ms total (over budget: null,
  never partial); for web content it also hashes the page's own `AXWebArea` subtree. A done step whose decision
  named a send, spend, pay, submit or delete that changed nothing halts the batch and ends the task with "I may
  have sent it; check before I try again." (never retried). With VoiceOver on
  (`NSWorkspace.isVoiceOverEnabled`), our release and the crash replay leave Chromium's flag on. A scroll
  judged on a slider, stepper or value indicator keeps identity; other scrolls check only the app.
