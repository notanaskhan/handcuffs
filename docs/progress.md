- 2026-12-23 voice decisions (human): "Atlas, …" required for a new task only while one runs; hands-free auto-off
  after 3 min idle (ADR 0068 amendment b). HCAppCore 514 tests green, lint green. Merged without deep review.
  Still queued: wait for a ~0.5 s typing pause before switching apps (input path; after vision-core lands).
- 2026-12-23 voice settle (human: "it should start listening and acting just after my first press"): the app ends a
  hands-free utterance when its words stop changing (1.5 s / 2.5 s unfinished). HCAppCore 516 green, lint green.
