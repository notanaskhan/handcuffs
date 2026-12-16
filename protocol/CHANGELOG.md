# Protocol changelog

Major version `v` lives in every message envelope (plan.md section 3). Additive changes bump the minor here and add golden fixtures.

## v1 (unreleased)
- Envelope schema (`schema/envelope.schema.json`, F001): `v` const 1, `id` `msg_…`, closed `type` enum of 20 types, `agent` `agt_…` (reserved `agt_session` for session-level messages), `ts_ns` uptime ns (Int64), `body` object; `additionalProperties: false`.
- Golden fixtures: `fixtures/envelope/{valid,invalid}/` (envelope only), `fixtures/valid|invalid/` (per-type, F002). All valid fixtures are canonical JSON.
- Known tension: the closed `type` enum plus `additionalProperties: false` means an older v1 peer rejects a new message type. Adding a type therefore needs the `hello` capability exchange (each side sends only types the peer listed) or a major bump.
- Per-type schemas (F002): `schema/defs.schema.json` (shared defs + one body per type), `schema/messages/<type>.schema.json` ×20, `schema/message.schema.json` (`oneOf` any message). Every object closed, every property required (null for absent), every integer bounded, every string length-bounded, no floats.
- Patterns end with `(?!\n)$` (envelope too): Python `re` lets `$` match before a trailing newline. Peers must use whole-string matching.
- Handshake direction: client sends `hello` (token, permissions, capabilities); brain answers `hello_ok` (types, `ticket_key`) or `hello_err`. Both carry secrets and are never logged.
- `act` and `bring_forward` carry `decision_id` so the client can recompute the gate ticket (plan § 4.3). Decision for F037: bind app bundle/pid, `live` and agent into the ticket as well.
- Evolution rule: a sender only uses fields introduced in minor N if the peer's `minor` ≥ N (closed bodies reject unknown fields). Known upcoming minor: observation images (Phase 3).
- Known schema/model differences (both in the safe direction; peers must reject both): whole-number floats such as `1.0` in integer fields (JSON Schema counts them as integers; strict models and the canonical-fixture check reject them) and lone UTF-16 surrogates in strings (jsonschema accepts; models reject). Everything else is held equal by `tests/contract/test_wire_differential.py`.
- `codec.parse` raises only `ValueError`s: `WireDecodeError` (bad JSON, too deep, huge integers, bad UTF-8, duplicate keys) or `pydantic.ValidationError`.
