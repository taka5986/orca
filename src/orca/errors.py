"""Errors the CLI prints without a traceback."""


class OrcaError(Exception):
    """An error that should be reported to the user without a traceback."""


class UsageError(OrcaError):
    """A bad invocation or local config problem. The CLI exits with status 2."""


class APIError(OrcaError):
    """The xAI API returned an error, or the response was not usable."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status
