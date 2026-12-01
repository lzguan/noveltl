from typing import Literal

NerUnavailableReason = Literal["not_configured", "unreachable"]


class NerUnavailableError(Exception):
    def __init__(self, reason: NerUnavailableReason, message: str) -> None:
        super().__init__(message)
        self.reason: NerUnavailableReason = reason


class NerValidationError(Exception):
    pass


class NerBatchNotFoundError(Exception):
    pass


class NerBatchConflictError(Exception):
    pass


class NerRequestError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
