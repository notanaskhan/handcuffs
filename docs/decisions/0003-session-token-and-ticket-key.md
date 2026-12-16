# 0003 — Session token lifetime and ticket keys

**Status:** accepted (F020, 2026-12-16)

**Context.** Plan § 3 calls the hello token "one-time". The client can crash and reconnect while the brain keeps running, and F037 needs tickets from an old session to be refused.

**Decision.**
- The session token is created once per brain launch, passed to the client in its environment, and accepted for that launch's lifetime, including reconnects. "One-time" means it is never reused across launches.
- The gate ticket key is fresh per authenticated session. The server takes a provider from `safety`, calls it once per successful hello, sends the key in `hello_ok`, and keeps no reference to it. Tickets minted under an earlier session's key fail on the new connection.
- Only one client at a time. The token is compared in constant time and never logged.

**Consequences.**
- A leaked token stays usable until the brain exits. This is mitigated by the 0700 run directory, the 0600 socket and the same-uid peer check, so only the user's own processes can reach the socket at all.
- Tickets can't be replayed across reconnects.

**Addendum (F020 security review).**
- A same-uid process could bind `brain.sock` first and pose as the brain to the client, which holds the Accessibility/Input grants. The client (F021) must therefore verify that the socket peer is the brain that spawned it (`LOCAL_PEERPID` equals its parent pid), or connect over an inherited descriptor.
- The client removes the token from its environment after reading it, and never passes it on to subprocesses.
