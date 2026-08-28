class PongCutError(Exception):
    """A user-facing PongCut failure."""


class NoRalliesError(PongCutError):
    """No rallies met the requested selection rule."""
