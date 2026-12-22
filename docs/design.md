# Design: two directions for the agent UI and onboarding

Status: **waiting for the human's pick** (asked 2026-12-22). Nothing in the shipping targets changes until one direction is chosen.
Scope: section 2 surfaces (character, menu bar, caption, cursor + highlight, step panel, done + undo, confirmation card, errors) and onboarding.

Mockups (each board shows every surface, rendered from SwiftUI with `ImageRenderer`):

| | Light | Dark |
|---|---|---|
| **A. Graphite** | `docs/design/graphite-light.png` | `docs/design/graphite-dark.png` |
| **B. Ink** | `docs/design/ink-light.png` | `docs/design/ink-dark.png` |

Re-render with `docs/design/mockups/render.sh`. It uses SwiftUI and AppKit only, nothing pinned, and it is not part of any SwiftPM target.

---

## Shared ground rules (both directions)

- **Native first.** Built from SF Pro (system font), SF Symbols, standard control sizes (28 pt buttons, 13 pt body) and `NSPanel`. Panels are **opaque**: a solid surface, a 1 px hairline and one soft shadow. No vibrancy, no blur, no glass, no gradients, no glow.
- **Never in the way.** The step panel, caption, done row and error row stack in one column under the menu-bar character, 8 pt below the menu bar and right-aligned to the icon. Width is 320 pt. If the agent's target rect would sit under that column, the column moves to the other top corner. It never moves over the target. The overlay (cursor + highlight) stays click-through, non-activating and at status-bar level, as F069 has it today. Panels never take the keyboard.
- **Stop wins.** On stop, the overlay hides first (0 ms, no fade). Then the panel switches to the stopped character with "Stopped. Nothing else will happen." No animation is allowed to delay hiding, input release or the stop path.
- **Motion never gates the agent.** The cursor glide runs while the action is being prepared, and the action posts when the glide lands, so it doesn't add time on top. Duration scales with distance and is capped (see each direction). Panel text changes are instant cross-fades. Nothing waits for an animation to finish before the next step.
- **Reduce Motion** (`accessibilityReduceMotion`): the cursor jumps to the target (no glide) and the highlight shows with a 100 ms opacity fade. The character's state changes swap glyphs with no movement. The listening bars become a static glyph.
- **Increase Contrast**: hairlines go to 30 % opacity, and secondary text uses the primary text colour at 80 %.
- **Contrast targets**: body text ≥ 7:1 and secondary text ≥ 4.5:1 on their surface. The accent used as text or as a button fill reaches ≥ 4.5:1 with its on-accent colour in both modes. Every hex below was chosen for that.
- **Menu bar**: the character is a template-style glyph in system ink at 18 pt. State is told by shape (eyes, tilt, outline), never by colour alone. The only colour that ever appears there is the needs-you badge.
- **Confirmation card** follows S-5 / F153: it shows the agent, the app, then the trusted `action:` and `why:` lines, then screen text. It is must-approve, and a timeout cancels. Allow is a real click only, enabled 0.6 s after the card appears (the button sits at 45 % opacity until then). It never takes the keyboard. Copy is warm ("Atlas wants to send this email"), and the controls stay sober.
- **Errors are one human sentence** plus what did or did not happen ("Nothing was typed.") and one suggestion. Never a code or a stack trace; the details go in the log.
- **Copy**: sentence case, no exclamation marks, verbs in the present continuous while acting ("Searching YouTube…") and in the past tense when done ("Done: playing lo-fi music").

---

## Direction A: Graphite

![Graphite light](design/graphite-light.png)

**Rationale.** Looks like it shipped with macOS: neutral greys that track the system appearance, SF Pro throughout, 12 pt continuous corners, and one signal colour (a burnt orange) used only for "the agent is touching this". The character is **Tile**, a rounded square with one sharp top-left corner. That corner is the pointer tip, so the menu-bar glyph and the on-screen cursor are literally the same object (brief § 5: "the character is the cursor"). Two vertical-capsule eyes give it a face without making it cute.
**Trade-offs.** It's the safest route to "first-party Apple" and the cheapest to build (system metrics, almost no custom type). The risk is that it's *too* quiet: the personality lives almost entirely in the Tile's eyes and the orange. Orange also sits near the system's recording/warning colours, so we keep it away from error states (errors use the character in grey, not orange).

### Palette

| Token | Light | Dark | Use |
|---|---|---|---|
| surface | `#FFFFFF` | `#2A2A2D` | panels, cards |
| raised | `#F4F4F6` | `#343437` | buttons, trusted-line box, permission list |
| hairline | `#000000` 10 % | `#FFFFFF` 12 % | 1 px borders, dividers |
| text | `#1C1C1E` | `#F2F2F4` | primary |
| text2 | `#5B5B60` | `#A6A6AB` | secondary (≥ 4.5:1) |
| text3 | `#8A8A8F` | `#76767B` | hints, countdown (large or non-essential only) |
| accent (Signal) | `#C4470A` | `#FF8A3D` | cursor, highlight, primary button, needs-you badge |
| on-accent | `#FFFFFF` | `#1F0F04` | text on accent (5.0:1 / 8.6:1) |
| success | `#1F7A36` | `#3DD263` | done |
| danger | `#C4161C` | `#FF5A4F` | destructive text only |

### Type (SF Pro, system)

| Role | Size / weight |
|---|---|
| Onboarding title | 22 Bold |
| Task line, card title | 14 Semibold/Medium |
| Body, steps, caption | 13–14 Regular; current step 13 Medium |
| Secondary | 12 Regular |
| Hints, keycaps, section labels | 11 Medium / 10 Semibold caps +0.8 tracking |
| Trusted lines | SF Mono 11.5 |

### Space, radius, shadow
- 4 pt grid. Panel padding 14, card padding 16, row gaps 7, section gaps 12.
- Radii (continuous): panel 12, control 7, keycap 4, highlight = target's own shape outset by 4 pt (capsule search field → capsule ring).
- Shadow: one layer, y 8, blur 18, black 16 % (light) / 45 % (dark), plus the hairline.

### Cursor + highlight
- Cursor: the Tile at 30 pt, filled in accent, with a 2 pt white keyline (readable on any page) and a 1 pt drop shadow. The hot spot is the sharp tip. Eyes are narrowed (acting).
- Glide: `spring(response: 0.28, dampingFraction: 0.9)`, i.e. 160–320 ms by distance (`120 ms + 0.25 ms/pt`, capped at 320 ms). It travels on a slight arc, not a straight line. It tilts −10° in flight and settles to 0° on arrival.
- Highlight: on arrival, a 2 pt accent ring and a 12 % accent fill, outset 4 pt and following the element's shape. It scales in from 1.04 → 1.0 over 120 ms ease-out. It stays while the action posts, then fades out over 150 ms. The ring is drawn from the AX frame, never from model text.

### Character: Tile, per state (menu bar 18 pt; panel 18–26 pt; onboarding 40 pt)

| State | Look | Motion |
|---|---|---|
| idle | filled, two vertical eyes | still; one blink every ~6 s (80 ms) |
| listening | eyes + three-bar mouth | bars follow mic level at 30 fps; no other movement |
| thinking | inset a little, eyes look up-right, one dot off the corner | the dot pulses opacity 1 → 0.3, 900 ms loop |
| acting | tilted −10°, eyes narrowed | tilt eases in over 120 ms; holds while acting |
| needs you | round eyes, accent badge top-right | badge pops 0.6 → 1.0 over 180 ms once; no loop |
| done | happy-arc eyes | arcs form over 150 ms; back to idle after 4 s |
| stopped | outline only, flat eyes | instant (no animation on the stop path) |

### Surfaces
- **Step panel**: Tile + "Atlas" + `esc esc` keycaps + Stop. Below: the task in 14 Medium, then the steps. Done steps get a grey check and secondary text. The current step gets an accent 70 % arc spinner (rotating, 1 s) and an ellipsis. New steps slide up 6 pt and fade in over 140 ms.
- **Caption**: a 44 pt-tall card with an accent level meter on the left, the live transcript (the last unconfirmed word in text3), and ⌃ ⌥ V keycaps on the right. It appears in 90 ms when the key goes down and leaves in 120 ms after release.
- **Done + Undo**: success Tile, "Done: playing lo-fi music", a tinted Undo button and a 2 pt bar that drains over 6 s, after which it collapses.
- **Confirmation card**: macOS-alert layout with the countdown bottom-left and Cancel / Allow bottom-right.
- **Onboarding**: 600 × 470 window with five steps (Welcome → What Atlas can do → Permissions → Model + key → Practice). The permissions list sits in a raised group box. Each row has an SF Symbol, the name, a plain reason, and either "Open Settings" (accent on the next one to do) or a live green "On" tick that polls every 500 ms.

---

## Direction B: Ink

![Ink light](design/ink-light.png)

**Rationale.** Native controls on a warmer, more editorial surface: paper whites and warm darks, near-black ink, and one deep forest green. The agent's "voice" (task line, caption, card titles, onboarding title) is set in **New York**, Apple's system serif. That gives Atlas a distinct presence while the controls stay pure SF Pro. The character is **Nib**, the classic arrow pointer made a little stouter, with one eye. It reads instantly as "a cursor that is someone". Targets are marked with four **corner marks**, like registration marks on a proof, instead of a ring.
**Trade-offs.** It has more personality and is more ownable: the serif voice, the arrow-with-an-eye and the corner marks don't look like any assistant we know of. It costs more care. The warm neutrals must not clash with the user's own apps. New York at small sizes needs testing, so we keep it ≥ 15 pt. And an arrow-shaped character risks being confused with the real mouse pointer, so Nib is always accent-filled with a white keyline and an eye, never black/white like the system arrow.

### Palette

| Token | Light | Dark | Use |
|---|---|---|---|
| surface (paper) | `#FBFAF6` | `#1F1E1B` | panels, cards |
| raised | `#F1EEE6` | `#2A2926` | buttons, trusted-line box |
| hairline | `#1B1A17` 14 % | `#F4F1EA` 13 % | borders, rules |
| text (ink) | `#1B1A17` | `#F4F1EA` | primary |
| text2 | `#5A564E` | `#B5B0A5` | secondary (≥ 4.5:1) |
| text3 | `#8C877D` | `#7C786F` | hints |
| accent (Forest) | `#17694A` | `#4CC38A` | cursor, corner marks, primary, badge, done |
| on-accent | `#FFFFFF` | `#0B2117` | 6.6:1 / 8.9:1 |
| danger | `#B3261E` | `#FF6B5E` | destructive text only |

### Type
| Role | Font |
|---|---|
| Onboarding title | New York 26 Regular |
| Task line, card title, done line | New York 15–16 Medium/Semibold |
| Caption (live transcript) | New York 17 Regular, accent caret |
| Controls, steps, body, hints | SF Pro 11–13 (as in Graphite) |
| Trusted lines | SF Mono 11.5 (never serif: these must look like data) |

### Space, radius, shadow
- 4 pt grid, same paddings as Graphite.
- Radii: panel 8, control 6 (crisper, like cut paper). The onboarding list uses open rows with rules (a 1 px ink rule on top, hairlines between) instead of a box.
- Shadow: wider and lighter, y 10, blur 24, black 10 % (light) / 50 % (dark).

### Cursor + highlight
- Cursor: Nib at 30 pt, accent fill, 2 pt white keyline, eye narrowed. The hot spot is the arrow tip (like the real pointer, so where it lands is unambiguous).
- Glide: the same timing budget as Graphite (120 ms + 0.25 ms/pt, cap 320 ms), but with `timingCurve(0.2, 0.0, 0.0, 1.0)` (quick start, long soft landing) on a slight arc. It tilts −12° in flight. Two short speed lines trail it only when the glide is longer than 200 ms.
- Highlight: four 11 pt corner marks (2.5 pt, round caps) in accent, outset 7 pt from the element. On arrival they converge from 10 pt further out over 140 ms ease-out. There is no fill, so the target's own pixels stay untouched and readable. They fade out over 150 ms after the action.

### Character: Nib, per state

| State | Look | Motion |
|---|---|---|
| idle | filled arrow, one round eye | still; blink every ~6 s |
| listening | eye + two sound arcs off the tip | arcs follow mic level (opacity), 30 fps |
| thinking | eye looks up, three dots beside the tip | dots step left to right, 300 ms each |
| acting | tilted −12°, eye narrowed, two speed lines | tilt eases in over 120 ms |
| needs you | eye wide, accent badge | one 180 ms pop, no loop |
| done | happy-arc eye | 150 ms; back to idle after 4 s |
| stopped | outline only, eye closed | instant |

### Surfaces
- **Step panel**: numbered steps on a thin vertical rule (a small timeline). The current number is filled accent; done numbers are paper with a hairline. The task line is in New York 16.
- **Caption**: a paper card with a 3 pt accent rule on the left. The transcript is in New York 17 with a blinking accent caret (steady caret under Reduce Motion), and the hint below reads "Listening. Let go of ⌃⌥V to send."
- **Done + Undo** and **Error**: as in Graphite, with the line set in New York.
- **Confirmation card**: Cancel and Allow are full-width and equal, with the countdown under them, so the two choices read as a balanced pair.
- **Onboarding**: Nib at 56 pt sits beside the title (a quiet "this is who's asking"). The rows are editorial (rule, icon, name, reason, button).

---

## Recommendation

**B. Ink.** It's the one that meets both halves of the brief: native-Mac quality (SF Pro controls, standard metrics, opaque `NSPanel`s, system serif) and something that is clearly *ours*. A pointer with an eye is the most direct way to show "the character is the cursor". The corner marks keep the target fully readable in the demo's hero shot, and New York gives Atlas a voice without any of the forbidden tropes. Graphite is the fallback if the human wants maximum "Apple-default" calm. The two share all the rules above, the timing budget and the layout, so switching later only changes tokens, the character drawing and the highlight style, not the architecture.

## Implementation notes (for after the pick)
- Tokens live in one `Theme` (colours as asset-catalogue-free `NSColor(name:dynamicProvider:)` pairs). Surfaces read only tokens.
- The character is drawn as one `Shape` plus a per-state overlay, as in `docs/design/mockups/Character.swift`. It is used for the menu bar (template image rendered at 18 pt @1x/@2x), the panel and the cursor (`AgentCursorView` replaces its disc). Per-agent colour (F111) replaces the accent on the cursor only, never the badge semantics.
- Mockup sources are reference only. The production views get written fresh, test-first, inside `HCAppUI` / `HCOverlay`.
