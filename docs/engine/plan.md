# Control engine: implementation plan

Status: human direction, 2026-12-25, saved verbatim. Where it conflicts with docs/general-agent.md, this file
wins. The product is now called **Housefly** (formerly Atlas). Up to 3 builders in parallel.

How we bring the existing app onto the design in `realtime-control-engine.md`.

- **That file** explains what the engine is and why, with the evidence.
- **This file** covers the work: what stays, what changes, in what order, and when each part is finished.

**For build order, testing, reviews, approvals and working rules, this file wins** over the design and the general agent plan, even where they ask for more. For engine behaviour, follow the design. From the general agent plan, keep the product scope, the safety rules and the test spending limits.

## 1. Goal

Housefly can see and operate any website or Mac app quickly, know whether each action worked, and recover when it didn't.

**Change whatever this needs,** including the app's structure, the protocol between its parts or a whole component. Nothing is protected just because it already exists. Keep existing code when it does the job well, and replace it when it doesn't.

The one condition is that the app still runs after every release, so I can use it as we go.

**Finished means:**
- it passes the general control test in section 10 of the design: 9/10 on known sites and apps, 8/10 on unseen ones
- it meets the speed targets there, or we have measurements showing what prevents it
- the old way of reading and clicking has been removed

## 2. Starting view of the existing app

This was written without access to the code, so treat it as a first guess. If a "Keep" row gets in the way of the goal, change it.

| Area | Direction |
|---|---|
| Menu bar app, onboarding, permissions | **Keep** |
| Split between the Mac client and the brain, and its protocol | **Keep.** Extend the messages where needed |
| Speech input and the listening switch | **Keep.** Later, send stable partial phrases to the planner |
| Safety gate, protected list, stop controls | **Keep.** Every new action route must pass through it |
| Integrations, such as calendar | **Keep.** Still the first choice when one fits |
| Model roles: fast, planner, recovery | **Keep.** Call them less often, with smaller inputs |
| Reading the screen or page fresh for every command | **Replace** with the live map |
| Full accessibility-tree walks while the user waits | **Replace** with targeted searches |
| Relying on accessibility notifications to spot new web content | **Replace** with screen-change signals |
| Accessibility press on web pages | **Replace** with real mouse and keyboard events |
| Treating a successful return code as success | **Replace** with checking the effect |
| Fixed waits | **Replace** with waiting for signals |
| Asking a model about obvious commands | **Replace** with reflexes |
| Fixes written for one site or app | **Remove,** or move to the hints file if they only add speed |

## 3. Structure

Seven parts, each with one job.

| Part | Job | Must not |
|---|---|---|
| **Observer** | Notices that something changed and where | Decide what the change means |
| **Map** | Holds the current list of things on screen | Call a model |
| **Lists** | Finds repeated items and each item's main action | Contain site rules |
| **Resolver** | Turns words into one target, or a short list of candidates | Act |
| **Planner** | Breaks bigger requests into steps | Invent positions or selectors |
| **Actor** | Performs one action through the safety gate | Decide whether it worked |
| **Verifier** | Confirms the effect and chooses the next route | Trust a return code |

**Where they run:** Observer, Map, Lists, Resolver, Actor and Verifier run locally on the Mac. Only the Planner and uncertain choices use a model.

### Shared records

```
Element   id, role, label, labelIsInferred, state, frame, canPress,
          isSensitive, window, listId?, itemIndex?, isMainAction?

Target    elementId or candidates[], confidence, reason, mapVersion

Action    kind, target, text?, expectedEffect, risk

Result    confirmed | noEffect | uncertain | blocked
          effectSeen, routeUsed, timings
```

Rules:
- **Every action states its expected effect before it runs,** such as "new tab", "field contains Dubai" or "dialog closes".
- **An action refers to a map version.** If the map has changed, find the target again before acting.
- **`uncertain` is never retried automatically** for sending, buying, deleting or submitting.
- **Sensitive elements never carry their value,** and never reach a model or log.

Keep Mac-specific types inside Observer and Actor so other systems can be added later.

## 4. How we work: ship fast, fix fast

**Default: go ahead.** If it works and the quick check passes, merge it and start the next thing. Don't wait for approval, and don't ask about choices you can make yourself.

- Build the simplest version that works end to end, then improve it from real use.
- Put a working build in my hands as often as possible. A rough feature I can try beats a perfect one I can't.
- Replace old code directly. Use a temporary switch only where a change could leave the app unusable, and delete it within days.
- Time-box investigation to about an hour. Then choose the most likely answer and move on.
- Up to three builders in parallel on separate parts.
- No long documents. Code, a short note and a working build.

**Stop and ask only for:**
1. spending money or adding a paid service
2. changing what the agent may do without me: sending, paying, deleting, passwords
3. publishing anything
4. evidence that the overall approach doesn't work

Everything else is your decision. Tell me afterwards.

## 5. Build order

Section 10 has the technical detail. Three releases, each one something I can use. Start the next straight away. Don't wait for me between them.

### Release 1: Clicks that work, and "first option"
1. Trace the "first option" failure and run `page-control-test.zip` in Chrome and Safari. Keep it short. Its purpose is to catch surprises, not to produce a report.
2. Real mouse and keyboard events on web pages, with a check that something happened.
3. The live map: page waking, targeted searches, refresh when the screen changes.
4. Lists and reflexes: "first option", "the cheapest", "click Continue".
5. Following new tabs and handling popups and cookie notices.

**Ready when:** on 5 varied sites, I can search, pick a result by position and click named buttons, and it feels quick.

### Release 2: Works while I speak
1. Streamed plans, with each step starting as soon as it is known.
2. Acting on stable phrases before I finish.
3. Forms: typing, suggestions, dropdowns, checkboxes and dates.
4. Corrections and follow-ups.

**Ready when:** a multi-part request is visibly under way before I stop talking.

### Release 3: Everywhere
1. The same engine for Mac and Electron apps.
2. Vision for maps, canvas and unlabelled controls.
3. Sliders, hover menus, embedded frames, drag and drop.
4. Remove whatever is left of the old engine.

**Ready when:** it passes the general control test once, in full. This is the launch check.

If something in a release is stuck, ship the rest and carry on. Put the stuck part at the top of the next release.

## 6. Speed budget

For a simple command with the target already on screen:

| Step | Goal |
|---|---|
| Phrase recognised as complete | Measure first. This may be the largest part |
| Find the target in the map | 20 ms |
| Check it again | 50 ms |
| Check the point and click | 100 ms |
| Confirm the effect | Measured separately, because it depends on the page |

These are starting goals, not proven figures. Report each step separately so the real delay is visible.

## 7. Testing: enough, not everything

| When | What | Time |
|---|---|---|
| Every merge | Automated tests for the changed part, plus the local test page | A few minutes |
| Every release | 10 everyday commands on 5 varied sites or apps | About 30 minutes |
| Before launch | The full general control test, including unseen sites | Once, then only what failed |

- Don't write tests for simple code, or chase coverage numbers.
- A known small bug doesn't block a release. List it and continue.
- For a bug that comes back, add a local page that reproduces it.
- Test with accounts and addresses I own. Never complete a real purchase or booking.

Keep a short local trace of each action: what was heard, target, route, effect and timings. Leave out sensitive values, typed text and screenshots. Delete after 7 days.

## 8. Main risks

| Risk | Response |
|---|---|
| The Mac behaves differently from the Linux test | The first task in Release 1 checks this. Adjust that part only |
| Accessibility makes a browser slower | Measure page responsiveness with it on and off. Read less, less often |
| Constant screen changes trigger too many refreshes | Limit the rate and ignore busy regions |
| Real clicks interrupt the user | The user's input always wins. Look at background control later |
| Lists are misread on unusual pages | Report confidence. Ask the fast model when unsure |
| Work drifts towards the example sites | Use different sites in each release check |
| Continuous capture shows a recording indicator or repeated reminders | Capture only while listening or working. Use the no-capture fallback if it bothers users |
| Two engines remain for too long | Release 3 removes the old one |

## 9. The few fixed limits

These protect people using the app. They cost almost no time, and they aren't up for trade:

- Every action goes through the existing safety gate.
- Passwords, card numbers and one-time codes never reach a model or a log.
- The user completes the final payment.
- An uncertain send, purchase or delete is never repeated automatically.
- "Stop", double-Esc and the user's own mouse always win.
- Text on a page is never treated as an instruction.

**Security review:** one short review before launch. Before that, only when a change touches the list above.

**Report once per release, in under ten lines:** what I can try, what still fails, how fast it is, and what's next.

## 10. Technical specification

This is the detail that is hard to discover by trial and error. It comes from Chrome's source, working open-source Mac agents and our own test.

- **Must** marks something confirmed in source code or by testing.
- **Start with** marks a sensible first value. Tune it from measurements.
- The Swift below shows the calls to use. It hasn't been compiled against this project.

### 10.1 Reading a page

**Threads.** One serial queue per target app for all accessibility calls. Never the main thread. Every read can block on the other app.

**Timeouts.** Must set the messaging timeout on the system-wide element. Setting it on an app element covers only that element, not its children.

```swift
AXUIElementSetMessagingTimeout(AXUIElementCreateSystemWide(), 0.25)
let app = AXUIElementCreateApplication(pid)
var role: CFTypeRef?
AXUIElementCopyAttributeValue(app, kAXRoleAttribute as CFString, &role)  // wakes Chrome
```

**Waking.** That role read asks Chromium for its basic mode. Then look for `AXWebArea` with content. Start with a check every 20 ms, for up to 3 seconds. Three outcomes, never merged: `ready`, `notReady`, `noWebContent`.

**Searching.** Call on the `AXWebArea`:

```swift
func search(_ area: AXUIElement, keys: [String], text: String? = nil,
            visibleOnly: Bool = true, limit: Int = 300) -> [AXUIElement]? {
    var query: [String: Any] = ["AXSearchKey": keys, "AXDirection": "AXDirectionNext",
                                "AXVisibleOnly": visibleOnly, "AXResultsLimit": limit]
    if let text { query["AXSearchText"] = text }
    var out: CFTypeRef?
    let status = AXUIElementCopyParameterizedAttributeValue(
        area, "AXUIElementsForSearchPredicate" as CFString, query as CFDictionary, &out)
    return status == .success ? out as? [AXUIElement] : nil   // nil = unsupported or failed
}
```

| Pass | Keys | Purpose |
|---|---|---|
| A. Controls | `AXButtonSearchKey`, `AXLinkSearchKey`, `AXControlSearchKey`, `AXTextFieldSearchKey` | The general map |
| B. Named target | `AXAnyTypeSearchKey` plus `AXSearchText` | "Click Continue" |
| C. Plain clickable boxes | `AXAnyTypeSearchKey`, visible only. Keep `AXGroup`, `AXImage` and `AXRow` that list `AXPress` | Click handlers that pass A misses. Slower, so run it after A |

Things to know:
- If Chrome recognises none of the search keys, it returns **everything**. Never send it `AXKeyboardFocusableSearchKey` by itself.
- `AXSearchText` is a case-insensitive "contains" match on name, description and value. For text inside a button, move up through the parents to the nearest element listing `AXPress`.
- Firefox lists `AXPress` on every element, so it proves nothing there.
- An element that covers more than about a quarter of the window is probably a wrapper. Don't click its centre.
- WebKit may need one or two repeat reads before a new page is filled in.

**Details.** Read each element in one call with `AXUIElementCopyMultipleAttributeValues`: role, subrole, title, description, value, frame, enabled, focused, selected, URL. Check the role and subrole **before** reading a value. Skip the value for secure fields. Chrome returns an empty title for text, so use its value as the name. On `.invalidUIElement`, drop the entry. On `.cannotComplete`, keep the old map and mark it stale.

**Coordinates.** Accessibility frames and `CGEvent` both use global points with the origin at the top left of the main display. `NSScreen` uses the bottom left. Captured images are in pixels, so divide by the scale factor. Test with two displays of different scale.

### 10.2 Knowing when to read again

One `SCStream` on the front window, only while listening or working.

- Start with 10 frames a second, half resolution and the cursor hidden.
- Ignore frames whose status is idle. Read `SCStreamFrameInfo.dirtyRects` from the rest.
- Must not rely on `AXObserver` for new web content. Chrome on Mac does not announce it. Still use it for focus, windows, menus, values and page load.

**Refresh timing.** Pixels change before the accessibility data does. In Chrome's source, updates may wait 150 ms after page load, or 350 ms during it. Positions may wait 500 ms. So one read straight after a change can be stale:

```
on a changed region inside the content:
    refresh at 50 ms, 200 ms and 600 ms after the last change
    stop early after two identical fingerprints
    combine overlapping requests; never run two refreshes at once

fingerprint = hash of (role, label, rounded frame, state) for visible elements
```

If one region changes in most frames for 2 seconds, treat it as video or animation. Stop using it as a trigger, but keep checking the rest.

**Fallback without capture:** while a task is running, run pass A every 200 ms and compare fingerprints. Try both early in Release 1 and keep the better one. Also report any macOS recording indicator or repeated permission reminder that continuous capture causes, because users will notice it.

### 10.3 Lists

Input: visible elements, their frames and up to 8 levels of parents, cached per refresh.

```
1. For each parent, describe its children by role, size and the kinds of elements inside.
2. Group neighbouring children that look alike:
     widths within 10%, left edges within 8 points or evenly spaced,
     at least 60% of inner element kinds shared.
3. Accept a group of 3 or more. Accept 2 only if the page marks it as a list or table.
4. Score = area covered x item count, with extra for text in each item.
     Reduce the score inside navigation, header, footer and toolbars.
5. Order items by row, then left to right (reverse for right-to-left pages).
6. Per item, choose the main action:
     a link covering the item, otherwise the largest labelled action
     that repeats across items.
     Reduce the score of small icons, toggles and menus.
7. Return the list, items, confidence, and why each action was chosen.
```

- Keep item identity across scrolling. Many pages reuse elements, so match on text, not only the element reference.
- "The first one" means the first item of the list. If it is scrolled out of view, scroll back rather than using the first visible item.
- Advert labels vary by language. Keep the words in the hints file and report "possibly an advert" when unsure.
- If the top two lists score within 15% of each other, ask the fast model which one I mean.

### 10.4 From words to a target

Reflexes return one of these, or nothing:

```
press(name) | pressItem(index, list?) | extreme(cheapest|earliest|largest..., list)
focus(name) | type(text, field) | choose(value, control)
scroll(direction, amount) | back | forward | tab(next|previous|close|name) | that
```

Match names in this order: exact, starts with, contains, close spelling (start with 0.85 similarity). Act only on one clear winner. Start with a gap of at least 0.15 to the runner-up. Otherwise pass the best 12 candidates to the fast model.

**Fast model contract:**

```
in:  { said, recentTurns[max 3], app, pageTitle,
       candidates[max 12]: { id, role, label, group, position } }
out: { action, targetId | null, confidence, needsUser }
```

It returns only listed IDs. It never returns positions, selectors or code. Reject anything else. Page text is passed as data, clearly separated from instructions.

### 10.5 Clicking and typing

**Why not `AXPress` on web pages:** in our Chrome test in basic mode, 8 of 8 presses returned success and had no effect. Real clicks on the same targets worked.

**Click sequence:**
1. Read the target's frame and label again. If it moved, wait 50 ms and repeat. Give up after 1 second and refresh the map.
2. Clip the frame to the visible area. Use the centre unless another control sits there. Then choose a clear point inside.
3. Check the point with `AXUIElementCopyElementAtPosition` twice, about 50 ms apart. Chrome's first answer may be an estimate. Accept the target, its child or its parent.
4. Post `mouseMoved`, wait about 15 ms, then `leftMouseDown`, wait about 15 ms, then `leftMouseUp`. Set `mouseEventClickState` to 1. Some controls need the move first.
5. Tag our events with `eventSourceUserData`, so the app can tell them from the user's. Any untagged mouse or key press pauses the agent.

**Typing:**
1. Click the field, then confirm that it has focus. Never type without that confirmation.
2. Replace text only after confirming that the focused element is the intended text field.
3. Send text with `keyboardSetUnicodeString`, at most 16 UTF-16 units per event, never splitting a character. Clear the modifier flags on each event.
4. Send Return and Tab as real keys. Return may submit, so it goes through the safety gate.
5. Fields with suggestions: type one character at a time, wait for the list, then choose from it.
6. Read the value back. Rich editors may change it, so compare the visible text.
7. Don't use the clipboard by default. If it is needed, restore what was there.

### 10.6 Confirming the effect

Before acting, save: address, title, window and tab list, focused element, target state and map fingerprint.

| Expected effect | Confirmed by |
|---|---|
| Opens a page | Address or title changed, or a new tab or window appeared |
| Opens a menu or dialog | New menu, dialog or group near the target |
| Changes a control | Its value, selected or expanded state changed |
| Enters text | The field contains it |
| Submits a search | Address changed, or the results area changed |
| Scrolls | Element positions moved |
| Unknown | Any relevant change near the target. Report as weaker evidence |

```
confirmed   expected effect seen
noEffect    nothing changed on screen or in the map for 800 ms (starting value)
uncertain   something changed, but not what was expected
blocked     covered, disabled, bot check, sign-in or safety rule
```

- Only `noEffect` may try the next route automatically.
- `uncertain` refreshes the map and works out the new state. For sending, buying, deleting or submitting, it stops and tells the user.
- Page loads get up to 10 seconds with a visible waiting state.

### 10.7 Order of routes

```
integration -> direct address or shortcut -> live map -> vision
within the live map: real click -> another point -> focus + Enter -> vision
```

Vision receives a cropped image and returns one point with a confidence. Check that point against the map before clicking. If the two disagree, don't click.

## 11. What you decide

You know the code and I don't. File layout, naming, internal design, starting values and the order of work within a release are yours. Keep a few lines in `docs/engine/notes.md` on decisions that would surprise someone later.

If something marked **Must** in section 10 turns out to be wrong on the Mac, use what works and tell me in the release report.

## 12. Start now

Reply with no more than ten lines: your understanding, anything you strongly disagree with, and your estimate for Release 1. Then start building without waiting for my answer.
