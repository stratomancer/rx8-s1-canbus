"""Mazda RX-8 Series 1 CAN/KWP2000 support for the Vgate vLinker FS adapter."""

from .constants import (
    BAUD_CANDIDATES,
    DEFAULT_HS_PROTOCOL,
    DEFAULT_HS_RAW_PROTOCOL,
    DEFAULT_MS_PROTOCOL,
    DEFAULT_MS_RAW_PROTOCOL,
    DEFAULT_RX_ID,
    DEFAULT_TX_ID,
    NRC_DESCRIPTIONS,
    RX8_CAN_IDS,
    RX8_PID_ALIASES,
    RX8_PIDS,
)
from .cli import app as cli_app, main as cli_main
from .exceptions import (
    AdapterCommandError,
    AdapterConnectionError,
    BufferFullError,
    BusBusyError,
    NegativeResponseError,
    NoDataError,
    Rx8CanError,
)
from .models import BytesLike, CanIdDefinition, PidDefinition
from .vlinker_fs import Rx8VLinkerFS

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "AdapterCommandError",
    "AdapterConnectionError",
    "BAUD_CANDIDATES",
    "BufferFullError",
    "BusBusyError",
    "BytesLike",
    "CanIdDefinition",
    "cli_app",
    "cli_main",
    "DEFAULT_HS_PROTOCOL",
    "DEFAULT_HS_RAW_PROTOCOL",
    "DEFAULT_MS_PROTOCOL",
    "DEFAULT_MS_RAW_PROTOCOL",
    "DEFAULT_RX_ID",
    "DEFAULT_TX_ID",
    "NegativeResponseError",
    "NRC_DESCRIPTIONS",
    "NoDataError",
    "PidDefinition",
    "RX8_CAN_IDS",
    "RX8_PID_ALIASES",
    "RX8_PIDS",
    "Rx8CanError",
    "Rx8VLinkerFS",
]
