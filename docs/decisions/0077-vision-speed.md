# 0077 Vision speed

Status: accepted, 2026-12-24 (human 2026-12-23: "it's slow … doesn't seem autonomous").

Live (steps log, 2026-12-23): first action 1.5–3.1 s, task 3.5–9 s for 1–2 step tasks; one extra model turn per
task only to say "done"; the early opening (planning while the user finishes) almost never used.

Decisions:
1. `task_done {summary}` custom tool (hc.providers.cu_tools, hc.cu.finish): a reply may end the task after its
   actions; honoured only last in the batch, only when every earlier call ran, only in a looping task. Not an
   action: never gated, posts nothing. Otherwise answered with a fixed error and the loop goes on.
2. The early opening also starts when the partial transcript has stayed the same for 0.5 s (hc.session.
   early_plan), at most 3 starts per utterance; the match key drops punctuation, fillers and a leading
   "[hey|ok] Atlas"; an opening older than 15 s is not used.
3. The computer-use adapter reuses the run pool's warmed keep-alive client.
4. The client's window reader bounds each AX node read by the remaining deadline.
5. Timing fields in `cu_end`: screen_ms, screens, settle_ms, gate_ms, done_early.

Hands-free (same day): SpeechTranscriber `.fastResults` on for live listening; without it volatile results
came in ~4 s bursts and the 1.5 s words-stable settle cut every utterance ~5.8 s in.
