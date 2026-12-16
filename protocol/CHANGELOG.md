# Protocol changelog

Major version `v` lives in every message envelope (plan.md section 3). Additive changes bump the minor here and add golden fixtures.

## v1 (unreleased)
- Envelope schema (`schema/envelope.schema.json`, F001): `v` const 1, `id` `msg_…`, closed `type` enum of 20 types, `agent` `agt_…` (reserved `agt_session` for session-level messages), `ts_ns` uptime ns (Int64), `body` object; `additionalProperties: false`.
- Golden fixtures: `fixtures/envelope/{valid,invalid}/` (envelope only), `fixtures/valid|invalid/` (per-type, F002). All valid fixtures are canonical JSON.
- Known tension: the closed `type` enum plus `additionalProperties: false` means an older v1 peer rejects a new message type. Adding a type therefore needs the `hello` capability exchange (each side sends only types the peer listed) or a major bump.
