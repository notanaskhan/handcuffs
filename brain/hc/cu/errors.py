"""The computer-use parse error (shared by hc.cu.actions and hc.cu.extras)."""


class CuParseError(ValueError):
    """A block we won't run; `str()` is fixed text for the model."""
