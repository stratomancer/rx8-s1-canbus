# Documentation

This package provides a production-oriented Python interface for monitoring and controlling CAN/KWP2000 data on a 2004 Mazda RX-8 Series 1 through a Vgate vLinker FS USB adapter on Linux.

## Documentation Contents

- [`api.md`](api.md) — public API reference for the package exports, constants, models, exceptions, and the `Rx8VLinkerFS` transport class.

## Package Overview

The package is organized into focused modules:

- `rx8_s1_canbus.vlinker_fs` — main adapter transport and request/response implementation
- `rx8_s1_canbus.constants` — protocol defaults, PID definitions, alias maps, and known CAN ID tables
- `rx8_s1_canbus.models` — shared dataclasses and bytes-like type definitions
- `rx8_s1_canbus.exceptions` — adapter and diagnostic exception hierarchy
- `rx8_s1_canbus.cli` — Typer-based CLI for live monitoring and PID discovery

## Intended Usage

Use this package when you need to:

- Read RX-8 diagnostic identifiers over CAN using service `0x22`
- Perform supported control operations using service `0x2F`
- Maintain a diagnostic session and tester-present flow
- Decode known cluster or module CAN broadcasts
- Build telemetry, tooling, or bench-test utilities around the RX-8 platform

## CLI Usage

The included `rx8-canbus` command can connect to the adapter and display live PID data.

Examples:

```bash
rx8-canbus monitor RPM ECT VSS --port /dev/vlinker_fs --bus HS
rx8-canbus monitor RPM ECT --include RPM --exclude COOLANT --count 20 --no-timestamp
rx8-canbus list-pids --include RPM
```

## Safety

- Use write/control functionality only when you fully understand the effect on vehicle systems.
- Avoid control operations on a moving vehicle.
- Verify all adapter and ECU behavior on your hardware before relying on automation.

## License

This project is distributed under the MIT License. See [`../LICENSE`](../LICENSE).

