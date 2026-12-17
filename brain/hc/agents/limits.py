"""Agent profile limits and defaults (F108, docs/sprints/F108.md "Schema"). Numbers only, so tests and the
future editor (F109) can show them."""

import re

NAME_MAX = 32
PERSONALITY_MAX = 1000
SPECIALTY_MAX = 1000  # equals prompts.planner.SPECIALTY_MAX (tested; agents may not import prompts)
NOTES_MAX = 4000
APPS_MAX = 32
MODEL_MAX = 100

DEFAULT_AVATAR = "default"
DEFAULT_COLOUR = "#4f7cff"
SELF_PREFIX = "dev.handcuffs"  # our own apps: never allowed in a profile
ON_DEVICE = "on_device"

ID = re.compile(r"agt_[A-Za-z0-9_-]{1,64}")
AVATAR = re.compile(r"[a-z][a-z0-9-]{0,23}")  # 24 max: a 32+ run would read as a key (ADR 0012)
COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
VOICE = re.compile(r"[A-Za-z0-9._-]{1,128}")
BUNDLE = re.compile(r"[A-Za-z0-9.-]{1,255}")  # core.refs.AppRef's rule
MODEL = re.compile(r"[A-Za-z0-9._:/-]{1,100}")  # telemetry.timing's model rule
MODEL_PATH_LIKE = re.compile(r"\.\.|^/|/$|:.*/")  # `..`, absolute, trailing slash, host:port/path
GEMINI_MODEL = re.compile(r"[A-Za-z0-9._-]+")  # providers.gemini.model_ok: one URL path segment
MODEL_KEY_LIKE = re.compile(r"(?i:sk-|aiza|xox[abp]-|ghp_)|[A-Za-z0-9]{32,}")  # telemetry.timing's too
KEY_ENV_TAIL = re.compile(r"[A-Z0-9_]{1,32}")  # after HC_<PROVIDER>_ (the routing.toml rule)
KEYCHAIN = re.compile(r"[a-z0-9][a-z0-9.-]{0,63}")
