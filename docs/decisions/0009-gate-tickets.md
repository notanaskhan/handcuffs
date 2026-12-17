# 0009 — Gate tickets

**Status:** accepted (F037, 2026-12-17)

**Context.** The client posts real input. It must act only on what the brain's safety gate decided, for
the agent, app and mode it decided, and only in the current session. F002 sketched
`HMAC(action_id ‖ decision_id ‖ canonical(op, args, fingerprint))`; the F003 review showed that
concatenation is ambiguous, and later notes (F017, F020, F041, F043) asked to bind agent, app and the live
flag, keep the key inside safety, re-check the claim after a confirm, and mint only from the confirm
queue's own approval. Contract: docs/sprints/F037.md rev 2.

**Decision.**
- **MAC.** `ticket = hex(HMAC-SHA256(key, canonical({"v": 1, "type": <"act"|"bring_forward">, "agent":
  <envelope agent>, "body": <body without "ticket">})))`. One canonical object: every body field (action
  and decision ids, live, app bundle id and pid, gen, target ref and fingerprint, op and args, wait_ms) is
  bound by construction, and `type` keeps an act ticket from passing as a bring_forward one. Envelope `id`
  and `ts_ns` are not covered.
- **Canonical writer.** `hc.core.canonical.canonical_bytes` (stdlib `json.dumps(sort_keys=True,
  separators=(",", ":"), ensure_ascii=False)` in UTF-8) is shared by `wire.codec.dump` and the MAC; Swift
  uses `HCProtocol.CanonicalJSON` (keys in UTF-8 byte order = code point order). Floats, non-str keys and
  lone surrogates raise, so a body that can't be written identically on both sides is never ticketed.
  Nothing normalises Unicode: NFC and NFD text are different bytes and different tickets.
- **Key.** 32 bytes from `secrets.token_bytes`, fresh per authenticated session
  (`TicketKeys.new_session`, the server's hello provider; the server passes the hex into `hello_ok` and
  keeps nothing). Both sides MAC with the 32 raw bytes (hex-decoded), never the hex text. A disconnect
  drops the key: nothing is minted until the next hello, and an old ticket fails against the new key.
- **Who may mint.** The gate records every Live allow/confirm decision in `hc.safety.ledger` with a digest
  of the evaluated Action and the act body derived from it at decide time (`hc.safety.ticket_body`).
  `TicketIssuer.issue` mints only for a recorded decision that `allowed_live()` passes, or for a
  `ConfirmedDecision`, which only `safety.tickets.confirmed()` makes, called only from
  `ConfirmQueue.confirm` with the queue's own approval (AST guardrail). Each record is consumed once per
  message type; a forged or edited GateDecision, a different Action, or a moved app claim raises.
- **Who builds acts.** `hc.act.dispatcher` builds `Act` only inside a function that takes a `GateTicket`
  (guardrail), validates it strictly and checks its body is byte-identical to the ticketed body. Live
  stays `held` until F036 arms it.
- **Client.** `HCTicket.TicketVerifier` reads `Bridge.ticketKey()` on every call, rebuilds the MAC input
  from the decoded `HCMessage`, and checks with `HMAC<SHA256>.isValidAuthenticationCode` (constant time,
  over bytes). Missing/malformed key or ticket, or a mismatch, is `bad_ticket`.
- **Redaction.** `ticket`, `ticket_key` and `token` wire fields are `repr=False`, and wire models never
  echo input in ValidationError text (`hide_input_in_errors`). Ticket types redact their repr.

**Addendum (F037 security and evaluator review).**
- **Approvals are one-shot and owned by safety.** `ConfirmQueue.confirm` calls `tickets.approve` with its
  own `Approved` (exact type name and fields), and `confirmed` consumes that recorded approval. A
  well-shaped `Approved` alone gets nothing. The request must match the decision's ids, agent, app and
  rule ids; F030 must build the shown text from the decided action.
- **Key epochs.** Every decision record, approval and ConfirmedDecision carries the ledger epoch.
  `new_session()` and `drop()` advance it and clear both stores, so nothing from an earlier client session
  can be ticketed.
- **Stop epochs.** A ConfirmedDecision carries the queue's stop check; a stop after the Yes (even after
  the queue is re-opened) refuses its ticket. `confirm` also re-checks the stop right after the answer.
- **No burning.** `issue` checks the record (match, epoch, action digest) before consuming it.
- **Confirmed decisions are registered and one-shot** (`hc.safety.ticket_registry`, importable only by
  `tickets.py`). `confirmed()` registers the exact object together with its decision, claims, epoch and
  stop check; `issue` accepts only a registered object, reads all of that from the registry entry (never
  from the object, so `object.__setattr__` changes nothing) and takes the entry out before minting. An
  object built with `__new__` is never registered. The key epoch is read when `Gate.decide` starts.
- **One ticket per confirmed decision, across message types.** After its act ticket a confirmed decision
  can't get a bring_forward ticket, so a confirmed action that needs one must request bring_forward
  before act (recorded on F049).
- **No copies.** TicketKeys refuses `copy`, `deepcopy` and pickling.
- **Guardrails.** Only `safety/tickets.py` touches `_MINT_TOKEN` or builds `ConfirmedDecision`,
  `GateTicket` and `TicketIssuer`. Nothing looks up `issue`, `confirmed`, `approve` or the token by string
  (`getattr`, `vars()[...]`, `methodcaller`). `Act`/`ActBody` may only be built inside the dispatcher's
  module-level `_act_from_ticket`. The wiring's key-rotation handle is named `rotate_key` and, with
  `TicketWiring`, is reachable only from `session/tickets_wiring.py` and `cli.py`.

**Docs and versions checked (2026-12-17).**
- Python 3.14.3 (pinned interpreter), `hmac.new` / `hmac.compare_digest`:
  https://docs.python.org/3.14/library/hmac.html (doc for 3.14.11). `secrets.token_bytes`:
  https://docs.python.org/3.14/library/secrets.html. Stdlib only, no new dependency.
- Apple CryptoKit `HMAC` (`authenticationCode(for:using:)`, `isValidAuthenticationCode(_:authenticating:using:)`,
  macOS 10.15+): https://developer.apple.com/documentation/cryptokit/hmac. System framework, no new package;
  toolchain Swift 6.1.2, deployment target macOS 26.

**Consequences.**
- Golden: `protocol/fixtures/tickets/golden.json` (from `tools/gen_ticket_golden.py`, fake key = ASCII
  `NOT-A-REAL-KEY-handcuffs-golden!`) is checked byte for byte by both languages: NFC vs NFD, escapes,
  nested args with null, keys whose code point and UTF-16 orders differ, and a positive NFD ticket.
- The ledger is in-process and bounded (1024 records, oldest dropped): an old undispatched decision may
  stop being ticketable, which fails closed.
- For F049: refuse a repeated `action_id` within a session (a replayed act carries a valid ticket).
- The CLI can't import safety (plan § 2.1), so the key wiring lives in `hc.session.tickets_wiring` and the
  CLI's `build_server` uses it; the server still never imports safety.
