"""F102 (protocol v1.7): the listen_status fixtures cover every state and refusal reason."""

from contract.test_messages import defs, load, type_of, valid


def test_listen_status_fixtures_cover_every_state_and_refusal_reason() -> None:
    """F102: one valid fixture per state and per refusal reason; `max_duration` is a state, not a reason."""
    states = set(defs()["listen_state"]["enum"])
    reasons = set(defs()["listen_refusal"]["enum"])
    assert {"max_duration", "finishing", "finished", "refused"} <= states
    assert {"private_mode_invalid", "speech_failed", "audio_failed"} <= reasons
    bodies = [load(p)["body"] for p in valid() if type_of(p) == "listen_status"]
    assert {b["state"] for b in bodies} == states
    assert {b["reason"] for b in bodies} == reasons | {None}
