from __future__ import annotations

import rx8_s1_canbus
from rx8_s1_canbus import Rx8VLinkerFS


def test_public_version_and_exports() -> None:
    assert rx8_s1_canbus.__version__ == "0.1.0"
    assert "Rx8VLinkerFS" in rx8_s1_canbus.__all__
    assert "RX8_PIDS" in rx8_s1_canbus.__all__
    assert "cli_main" in rx8_s1_canbus.__all__


def test_alias_resolution_and_pid_decode() -> None:
    adapter = Rx8VLinkerFS(connect_immediately=False)

    assert adapter.resolve_pid("RPM") == 0x000C
    assert adapter.resolve_pid("0x000d") == 0x000D
    assert adapter.decode_pid(0x000C, bytes.fromhex("1AF8")) == 1726.0


def test_known_can_frame_decode() -> None:
    adapter = Rx8VLinkerFS(connect_immediately=False)

    decoded = adapter.decode_known_can_frame(0x201, bytes.fromhex("1AF8000028D0"))

    assert decoded["raw_rpm"] == 0x1AF8
    assert decoded["raw_speed"] == 0x28D0
    assert round(decoded["speed_kmh"], 2) == 4.48
