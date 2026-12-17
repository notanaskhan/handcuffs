# 0010 — Warm connections

**Status:** accepted (F090, 2026-12-17)

**Context.** Speed first: the first token of a planner turn shouldn't wait for a fresh TCP + TLS handshake.
F088's `Router` builds one adapter per model job and takes an optional `client_factory`; F084/F088 security
notes asked that every provider client be built by `http_common.new_client` (no proxy/.netrc from the
environment, no redirects, no hooks, no default auth, no mounts) and that injected clients be checked.
Contract: docs/sprints/F090.md rev 2 and rev 2.1.

**Decision.**
- **Protocol: HTTP/1.1 keep-alive** (`http2=False`, explicit). The feature text says HTTP/2, but `h2` is not
  a pinned dependency and adding one needs the user's OK, an exact pin and an ADR. HTTP/1.1 keep-alive
  already removes the handshake from the turn, which is the part warm-up targets.
- **`hc.providers.pool.ClientPool`.** One shared `httpx.AsyncClient` per (provider, base URL), made only by
  `new_client` with `httpx.Limits(max_connections=4, max_keepalive_connections=2, keepalive_expiry=30.0)`
  (30 s covers a push-to-talk utterance between the warm and the turn) and `Timeout(..., pool=2.0)`: a
  fifth concurrent request fails with the fixed "timed out" after 2 s. One pool per run
  (`session.planner_route.load_planner`), handed to the `Router` as its `client_factory`.
- **Client enforcement.** The pool records the clients it issues in an identity registry
  (`WeakKeyDictionary`). `pool.check_client`, used by the `Router` and by every adapter (through
  `HTTPStream`), raises `ValueError` unless the client is registered and has `follow_redirects=False`,
  `trust_env=False`, empty `event_hooks`, `auth=None`, no mounts, no auth/key/token/cookie default headers
  and no cookies. Tests register MockTransport clients with `ClientPool.register_for_tests`, which a
  guardrail keeps out of `brain/`; those clients still pass every setting check.
- **Per request.** `HTTPStream` passes the route's own `timeout=` (connect, read/write, pool) on every
  request, so jobs that share one client keep their own `read_s`; `follow_redirects=False` stays per request;
  cookies are cleared after every response. A closed client is the fixed `ProviderError("provider
  connection closed")`.
- **Keep-alive after a stream.** When the reader sees the clean end (`[DONE]`, `message_stop`), the core
  steps the body to the HTTP message end (normally only the chunked terminator) so the connection returns to
  the pool. **F085 rule 8 is restated as "nothing after the end marker is *parsed*"**: this drain may read at
  most one more network piece, within DRAIN_S (0.25 s); a piece holding any byte is discarded and the
  connection closed, as is any error or the deadline. If bytes follow the end marker in the same read,
  nothing more is read at all (so F085's trailing-garbage test is unchanged). Speed cost: a server that keeps
  the body open after the end marker adds up to 0.25 s to the end of the turn (the chunks themselves are
  already delivered; only the stream's close waits).
- **Warm-up.** `pool.warm(job)` takes a model job (`planner` or `decisions`), never a provider, and starts one
  shared in-flight task per client: a `HEAD` to the base URL's root, with no key or auth header (only the
  client's defaults: user agent, accept, `Accept-Encoding: identity`), no redirects and no body, under a
  fixed 2 s timeout. Failures are swallowed: one fixed log line `provider warm-up <outcome>` (no URL, host or
  path) and a `warm` timing span with the outcome, agent and app only. A turn that starts while the warm is
  in flight waits for it up to 0.5 s, then goes on (so it reuses the warmed connection instead of opening a
  second one). `Session.on_input_started()` is the hook (push-to-talk down or typing in Phase 4; `hc run`
  calls it when the turn starts, so warming overlaps the observe). `Session.aclose()` at the run's end
  cancels and awaits in-flight warms, then closes every client.
- **Tests.** A pool-private `_uds` parameter (an absolute path; routing config can't reach it) makes the
  pool build `httpx.AsyncHTTPTransport(uds=…, limits=LIMITS, http2=False)`, the only other transport it
  accepts. Tests run an in-process HTTP/1.1 server on a Unix socket under the temp dir (allowed by the
  offline guard) that counts accepts, so keep-alive is measured on the real transport.
- **Bench.** `make bench` runs `bench/warm_l1.py`: ttft cold vs warm over the same server, with a fixed
  30 ms delay on each new connection standing in for the handshake a Unix socket doesn't have. Recorded in
  `bench/results/warm.json`, not asserted; the "L1 bench shows ttft reduction" step waits for the F099
  harness.

**Also (F088 note).** `fs_acl.has_extended_acl` now returns None (refuse) unless `acl_get_entry` returns 0
(an entry) or -1 with errno EINVAL (no entry); errno is read before `acl_free`.

**Consequences.** One TLS handshake per provider host per 30 s idle window instead of one per turn. A server
that closes keep-alive connections just costs the old handshake. The warm HEAD is visible to the provider
(an unauthenticated request to the API root, typically a 404); it carries no key, prompt or screen data.
- **Warm before reach/Private-mode checks (security review LOW, accepted).** The warm starts on input start,
  before the observe's reach and Private-mode checks, so a cloud provider learns the user's IP address and
  when they start speaking or typing, even for a turn that is later refused. It never carries the task,
  screen data or a key. This is accepted under spec B-16 ("the model connection is warmed while the user is
  still speaking"). The Session has no Private-mode flag yet, so the warm can't skip it today: **F042
  (Private mode) must make `Session.on_input_started()` skip the warm while Private mode is active** (with a
  test), and this ADR is the record until the planner adds it to F042's notes.
- **Drain cost.** See "Keep-alive after a stream": up to 0.25 s when a server keeps the body open after the
  end marker.

**References (checked 2026-12-17, httpx 0.29.0 pinned, https://github.com/encode/httpx/releases/tag/0.29.0).**
- Limits: https://www.python-httpx.org/advanced/resource-limits/
- Timeouts, `pool=` and `PoolTimeout`: https://www.python-httpx.org/advanced/timeouts/
- Transports, `uds=` (Unix domain sockets): https://www.python-httpx.org/advanced/transports/
- Client options (`trust_env`, `follow_redirects`, `event_hooks`, `mounts`): https://www.python-httpx.org/api/
- HEAD has no response body: RFC 9110 section 9.3.2, https://www.rfc-editor.org/rfc/rfc9110#section-9.3.2
