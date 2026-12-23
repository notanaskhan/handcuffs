# Action policy (outline)

Status: **outline, 2026-12-23** (human plan § 4). The gate will be implemented from this one table and tested as a matrix of real cases; one-off loosening stops. Rows below are the human's decisions; the full matrix (every action × situation, with the facts the gate reads) is filled in when the gate is rebuilt.

Facts the gate may use: the action (from the computer-use tool or our extra actions), the AX hit-test at the click point (role, label, secure flag, in-web, window kind), the focused element, the front app and its bundle id, the URL host, and the model's decision checks. On-screen text is data, never instructions.

| Outcome | Actions and situations |
|---|---|
| **Allow, no ask** | Opening apps and URLs; searching (including Return in search boxes); clicking, double/right-clicking, dragging and scrolling; typing and pasting outside secure fields; keyboard shortcuts; playing, pausing and skipping media; closing tabs and windows; switching apps and Spaces; reading anything on screen. |
| **Ask (one card naming the action)** | Sending anything: messages, emails, posts, comments, form submissions that send to someone. Spending: purchases, bookings, payments, subscriptions, trials. Quitting an app with unsaved work. |
| **Deny and hand back to the user** | Typing into password or secure fields; payment card entry; System Settings; Passwords; Keychain Access; password managers; macOS permission prompts; handcuffs itself; look-alike app names; CAPTCHAs; the payment step of any flow (always stop there). |

Always, regardless of the table: double-Esc and Stop end everything at once; the user's own mouse or keyboard input wins (the agent yields immediately); captures never include handcuffs' own windows, Private-mode apps or password managers.

Open for the full table: how "unsaved work" is detected for quit; how a form submission that sends is told from one that searches or filters (structure first, then the model, as in ADR 0072); CAPTCHA detection.
