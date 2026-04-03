from __future__ import annotations

from rx8_s1_canbus import Rx8VLinkerFS


def test_clean_adapter_output_removes_echo_and_prompt() -> None:
    response = "ATI\r\rSTN1170 v5.6.18\r>"
    lines = Rx8VLinkerFS._clean_adapter_output("ATI", response)

    assert lines == ["STN1170 v5.6.18"]


def test_extract_can_frames_and_reassemble_single_frame() -> None:
    frames = Rx8VLinkerFS._extract_can_frames(["7E8 05 62 00 0C 1A F8"])

    assert frames == [(0x7E8, [0x05, 0x62, 0x00, 0x0C, 0x1A, 0xF8])]
    assert Rx8VLinkerFS._reassemble_isotp(frames) == [0x62, 0x00, 0x0C, 0x1A, 0xF8]


def test_reassemble_isotp_multi_frame() -> None:
    frames = [
        (0x7E8, [0x10, 0x0A, 0x62, 0xE2, 0x1B, 0x41, 0x42, 0x43]),
        (0x7E8, [0x21, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A]),
    ]

    payload = Rx8VLinkerFS._reassemble_isotp(frames)

    assert payload == [0x62, 0xE2, 0x1B, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x47]
