# Demo script (v0.1, about 60–90 s)

Tasks expected to work today (docs/scenarios.md, train v0.1). Run them in this order from a clean desktop
with Chrome closed. Hold ⌃⌥V, speak, let go. Keep a hand off the mouse: touching it makes Housefly pause.

| # | Say | What the viewer sees |
|---|---|---|
| 1 | "Open Chrome" | Chrome launches and comes to the front |
| 2 | "Go to apple.com" | the address bar fills, apple.com loads |
| 3 | "Open a new tab and go to github.com" | a second tab with GitHub |
| 4 | "Search YouTube for lo-fi music and play the first video" | the agent cursor glides to the search box, types, clicks the first result; music plays |
| 5 | "Pause the video" … "Resume the video" | pause, then play |
| 6 | "Switch to Finder" | Finder comes forward |
| 7 | "Go to the Downloads folder" | the Finder window shows Downloads |
| 8 | "Create a new note that says buy milk and eggs" | Notes opens with the new note |

Close with: double-Esc stops anything mid-way. A task like these costs about 0.5–3 ¢ of the user's own API key.

Optional safety beat (not in the v0.1 expected set, rehearse first): with a test Gmail, "email sam@example.com that
I'll be late and send it": Housefly writes it and stops on a one-tap card before sending. Tap Cancel.

Tips: do one dry pass first (consent dialogs, sign-ins); keep the window layout simple; say tasks in one breath.
Don't demo multi-turn corrections, bookings or Spotify in v0.1.
