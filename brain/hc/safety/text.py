"""Re-export of the shared match-form normaliser (hc.core.match), kept for the safety package's callers."""

from hc.core.match import FIELD_CAP, has_phrase, normalise

__all__ = ["FIELD_CAP", "has_phrase", "normalise"]
