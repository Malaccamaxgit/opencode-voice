"""Errors the HTTP layer maps to status codes."""


class CaptureError(RuntimeError):
    """Carry a capture exception from the wake precapture thread to listen."""


class ConflictError(RuntimeError):
    """Another client or operation owns the resource."""

    def __init__(self, message: str, code: str = "busy"):
        super().__init__(message)
        self.code = code


class ServiceUnavailable(RuntimeError):
    """The daemon is shutting down."""


class InferenceWorkerError(RuntimeError):
    """A child inference process timed out, failed, or was lost."""


class WorkerTimeoutError(InferenceWorkerError):
    pass


class InferenceOperationError(RuntimeError):
    """The child is alive and one request failed."""
