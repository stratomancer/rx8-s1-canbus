"""Custom exceptions for RX-8 CAN and diagnostic operations."""


class Rx8CanError(Exception):
    """Base exception for RX-8 CAN and diagnostic errors."""


class AdapterConnectionError(Rx8CanError):
    """Raised when the USB adapter cannot be opened or initialized."""


class AdapterCommandError(Rx8CanError):
    """Raised when the adapter reports an error for an AT/ST command."""


class NoDataError(Rx8CanError):
    """Raised when the ECU reports NO DATA."""


class BufferFullError(Rx8CanError):
    """Raised when the adapter reports BUFFER FULL."""


class BusBusyError(Rx8CanError):
    """Raised when the adapter reports BUS BUSY."""


class NegativeResponseError(Rx8CanError):
    """Raised when the ECU returns a negative response frame."""

    def __init__(self, service_id: int, nrc: int, message: str) -> None:
        super().__init__(message)
        self.service_id = service_id
        self.nrc = nrc
