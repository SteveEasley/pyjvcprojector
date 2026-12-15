"""Error classes."""


class JvcProjectorError(Exception):
    """Projector error."""


class JvcProjectorConnectionError(JvcProjectorError):
    """Projector connection error, such as an unreachable host or network."""


class JvcProjectorTimeoutError(JvcProjectorError):
    """Projector timeout error."""


class JvcProjectorReadWriteTimeoutError(JvcProjectorTimeoutError):
    """Projector read timeout error."""


class JvcProjectorAuthError(JvcProjectorError):
    """Projector auth error."""


class JvcProjectorCommandError(JvcProjectorError):
    """Projector command-level error."""
