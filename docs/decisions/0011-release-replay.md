# 0011 — Releasing held keys left by an earlier session

**Status:** accepted (F033, 2026-12-17; human decision on the startup replay)

**Context.** A client killed by SIGKILL or a crash can't release the keys and buttons it holds, so the
target app keeps them held (a stuck ⌘ turns the user's next `q` into ⌘Q). F033 writes the held ledger to
`<run dir>/held-input.json` before each Live down, and the next client start releases what's in it. That
start may be a Rehearsal session, and CLAUDE.md says nothing posts real input unless the session is Live
and confirmed.

**Rule.** Releasing keys left by an earlier session is the last step of that earlier, confirmed Live
session's own stop. It is not new input.

**Why a release isn't input.** A key-up or button-up only undoes a down that the user already authorised
in Live. It can't type, click, choose or send anything new. Without it, the earlier session's action stays
in effect against the user's will.

**Constraints** (docs/sprints/F033.md Rev 2):
1. **Releases only:**
   - entries are `op: release`;
   - the replay uses only a sealed ledger's `releaseAll()`;
   - a static test bans any down in the replay code.
2. **Live-written only:** the file is written only before a Live down and records `mode: live`. Anything
   else is rejected.
3. **Same pid, same launch date:** an up goes only to the recorded pid while its bundle id and launch date
   both match. Anything else (gone, changed or unknown) is skipped and logged.
4. **Visible:** one stderr line with the count, plus one counts-only record in
   `~/Library/Logs/handcuffs/client-events.jsonl`.
5. **Kill switch:** `--no-release-replay` (passed to the client as `HC_NO_RELEASE_REPLAY=1`) skips the
   replay and leaves the file in place.

**Consequences.**
- A down whose launch date can't be read is still released by the live session itself, but never by a
  replay.
- A client that's never started again leaves keys held. The proposal for a release-only client run by the
  brain is in the F033 contract.
- The file has no fsync: it survives a process crash through the page cache, and a kernel panic or power
  loss restarts the target apps anyway.
