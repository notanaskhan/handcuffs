# 0084 Sends: never ask (user setting)

Status: accepted, 2026-12-25. Human: "all sends should go through, I want to implement the never ask rule until
specified otherwise."

- routing.toml `[planner] sends = "never_ask"` (default `"ask"`) gives the session's gate the shipped confirm rules
  with the send flip on (hc.session.send_policy → hc.safety.stages send flip, name_floor send/submit): every send
  reading (Send/Reply/Post/Submit buttons in any language, Return in a message field, line breaks) runs with
  `note:always_confirm.send`, no card, no voice question, no recipient check blocking it.
- Still asks: the strict send floors (a Return in a terminal, ctrl+m/j/o, control characters, the structural
  search floor), money (spend, a money Return), delete >10, grants, unreadable facts; hard denies unchanged
  (password/card fields, System Settings, password managers, CAPTCHAs, payment step completed by the human).
- The vision path still holds every send 3 s ("Sending in 3s, say cancel"; stop / double-Esc / speaking cancels).
- The user's own words still win: "don't send", "wait", "draft only" are the model's to honour (the asked read
  no longer gates sends, so this rests on the planner).
- Residual risk accepted by the human: a page or email that tricks the model can make it send; the countdown is
  the last chance to stop it. Revert: set `sends = "ask"` (or remove the line).
- The shipped default stays "ask" (other installs, the CLI and tests).
