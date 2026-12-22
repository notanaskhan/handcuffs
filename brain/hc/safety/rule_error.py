"""The one error a broken shipped rules or data file raises at start (F018; F192 moved it here so the launch
rules and the confusables loader can raise it without importing hard_deny). `hc.safety.hard_deny.RulesError`
is this class; a session maps it to exit 10 (`RULES_BROKEN`)."""


class RulesError(ValueError):
    """The rules file is missing a rule, has unknown keys or bad values. Raised at start, never later."""
