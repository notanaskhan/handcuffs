"""Scrub provider error text before it goes anywhere (spec S-11: no secrets in errors, logs or crashes).

The one pattern set lives in `hc.core.redact` (F087 rev 2); this module re-exports it so provider code
keeps importing from here. `scrub` is for short error messages, `scrub_text` for longer text.
"""

from hc.core.redact import MASK, MAX_LEN, SCAN_LEN, scrub, scrub_text

__all__ = ["MASK", "MAX_LEN", "SCAN_LEN", "scrub", "scrub_text"]
