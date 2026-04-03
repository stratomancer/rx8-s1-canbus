#!/usr/bin/env python3
"""Simple vLinker / CAN / OBD-II debug utility for RX-8 troubleshooting."""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass
from typing import Iterable, Sequence

import serial


DEFAULT_PORT = "/dev/ttyUSB0"
DEFAULT_BAUDRATE = 115200


@dataclass
class CommandResult:
    command: str
    lines: list[str]
    raw: str


def clean_lines(command: str, response: str) -> list[str]:
    prompt_free = response.replace(">", "")
    parts = [line.strip() for line in prompt_free.replace("\r", "\n").split("\n") if line.strip()]
    normalized_command = command.replace(" ", "").upper()
    cleaned: list[str] = []
    for part in parts:
        if part.replace(" ", "").upper() == normalized_command:
            continue
        cleaned.append(part)
    return cleaned


def read_until_prompt(adapter: serial.Serial, timeout: float) -> str:
    deadline = time.time() + timeout
    data = bytearray()
    while time.time() < deadline:
        chunk = adapter.read(1024)
        if chunk:
            data.extend(chunk)
            if b">" in data:
                break
        else:
            time.sleep(0.01)
    return data.decode("ascii", errors="ignore")


def send_command(adapter: serial.Serial, command: str, *, timeout: float = 1.0) -> CommandResult:
    adapter.reset_input_buffer()
    adapter.reset_output_buffer()
    adapter.write(f"{command}\r".encode("ascii"))
    adapter.flush()
    raw = read_until_prompt(adapter, timeout)
    return CommandResult(command=command, lines=clean_lines(command, raw), raw=raw)


def print_result(result: CommandResult) -> None:
    print(f"$ {result.command}")
    if result.lines:
        for line in result.lines:
            print(f"  {line}")
    else:
        print("  <no response lines>")


def configure_for_hs_can_obd(adapter: serial.Serial) -> None:
    setup_commands: Sequence[tuple[str, float]] = (
        ("ATZ", 1.5),
        ("ATE0", 1.0),
        ("ATL0", 1.0),
        ("ATS0", 1.0),
        ("ATH1", 1.0),
        ("ATAL", 1.0),
        ("ATSP6", 1.0),
        ("ATDPN", 1.0),
    )
    for command, timeout in setup_commands:
        print_result(send_command(adapter, command, timeout=timeout))


def run_adapter_info(adapter: serial.Serial) -> None:
    print("== Adapter identification ==")
    for command, timeout in (("ATI", 1.0), ("STI", 1.0), ("AT@1", 1.0), ("ATDPN", 1.0)):
        print_result(send_command(adapter, command, timeout=timeout))


def run_obd_tests(adapter: serial.Serial, pids: Iterable[str]) -> None:
    print("== OBD-II functional checks ==")
    for pid in pids:
        print_result(send_command(adapter, pid, timeout=1.2))


def run_can_monitor(adapter: serial.Serial, seconds: float) -> None:
    print(f"== Passive CAN monitor ({seconds:.1f}s) ==")
    adapter.reset_input_buffer()
    adapter.reset_output_buffer()
    adapter.write(b"ATMA\r")
    adapter.flush()

    deadline = time.time() + seconds
    captured = bytearray()
    while time.time() < deadline:
        chunk = adapter.read(1024)
        if chunk:
            captured.extend(chunk)
        else:
            time.sleep(0.01)

    adapter.write(b"\r")
    adapter.flush()
    time.sleep(0.2)
    captured.extend(adapter.read_all())

    text = captured.decode("ascii", errors="ignore")
    lines = [line.strip() for line in text.replace("\r", "\n").split("\n") if line.strip()]
    meaningful = [line for line in lines if line not in {"ATMA", "STOPPED", ">"}]
    if meaningful:
        for line in meaningful[:50]:
            print(f"  {line}")
        if len(meaningful) > 50:
            print(f"  ... ({len(meaningful) - 50} more lines omitted)")
    else:
        print("  No CAN traffic captured.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Debug vLinker communication, OBD-II responses, and passive CAN activity.",
    )
    parser.add_argument("--port", default=DEFAULT_PORT, help="Serial adapter path.")
    parser.add_argument("--baudrate", type=int, default=DEFAULT_BAUDRATE, help="Serial baud rate.")
    parser.add_argument(
        "--timeout",
        type=float,
        default=0.5,
        help="Serial read/write timeout in seconds.",
    )
    parser.add_argument(
        "--monitor-seconds",
        type=float,
        default=3.0,
        help="Passive CAN sniff duration in seconds; 0 disables monitoring.",
    )
    parser.add_argument(
        "--skip-obd",
        action="store_true",
        help="Skip OBD-II functional checks.",
    )
    parser.add_argument(
        "--skip-monitor",
        action="store_true",
        help="Skip passive CAN monitoring.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    print(f"Opening {args.port} at {args.baudrate} baud")
    try:
        with serial.Serial(
            port=args.port,
            baudrate=args.baudrate,
            timeout=args.timeout,
            write_timeout=args.timeout,
            exclusive=True,
        ) as adapter:
            run_adapter_info(adapter)
            print()
            configure_for_hs_can_obd(adapter)
            print()

            if not args.skip_obd:
                run_obd_tests(adapter, ("0100", "010C", "0105", "0902"))
                print()

            if not args.skip_monitor and args.monitor_seconds > 0:
                run_can_monitor(adapter, args.monitor_seconds)

    except serial.SerialException as exc:
        print(f"Serial error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())