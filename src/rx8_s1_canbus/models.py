"""Shared data models and type aliases for the RX-8 CAN package."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple, Union

BytesLike = Union[bytes, bytearray, Sequence[int]]


@dataclass(frozen=True)
class PidDefinition:
    """Definition of an RX-8 diagnostic PID or DID."""

    pid: int
    name: str
    supported_sids: Tuple[int, ...]
    units: Optional[str] = None
    decoder: Optional[str] = None
    note: str = ""


@dataclass(frozen=True)
class CanIdDefinition:
    """Definition of a known RX-8 broadcast CAN frame."""

    arbitration_id: int
    name: str
    length: int
    description: str
