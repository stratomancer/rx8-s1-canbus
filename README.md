# rx8-s1-canbus

Production-oriented Python package for monitoring and controlling the CAN bus and diagnostic PIDs of a 2004 Mazda RX-8 Series 1 using a Vgate vLinker FS USB adapter on Linux.

## Features

- High-speed and medium-speed CAN bus switching for the vLinker FS
- KWP2000 and ISO-TP diagnostic request handling over CAN
- Built-in Mazda RX-8 PID, alias, and known CAN frame definition tables
- PID read and control helpers for Ford-style `0x22` and `0x2F` services
- Live polling loop suitable for telemetry and logging integrations
- Raw CAN frame injection support for cluster simulation and bench testing
- `src/` layout scaffold suitable for GitHub and PyPI publication

## Project Layout

```text
.
├── .github/workflows/ci.yml
├── docs/
│   ├── api.md
│   └── index.md
├── pyproject.toml
├── README.md
├── src/
│   └── rx8_s1_canbus/
│       ├── __init__.py
│       ├── constants.py
│       ├── exceptions.py
│       ├── models.py
│       ├── py.typed
│       └── vlinker_fs.py
└── tests/
```

## Documentation

- Package overview: [`docs/index.md`](docs/index.md)
- API reference: [`docs/api.md`](docs/api.md)

## CLI Utility

The package includes a Typer-based CLI entry point for connecting to the adapter and displaying live RX-8 PID data:

```bash
rx8-canbus monitor RPM ECT VSS --port /dev/vlinker_fs --bus HS --include RPM --exclude COOLANT
```

Useful CLI commands:

- `rx8-canbus monitor ...` — connect to the adapter and display live PID samples
- `rx8-canbus list-pids` — list built-in RX-8 PID definitions

Example with filtering and bounded output:

```bash
rx8-canbus monitor RPM ECT IAT --count 10 --include RPM --include IAT --exclude COOLANT --no-timestamp
```

## Installation

```bash
python3 -m pip install rx8-s1-canbus
```

For local development:

```bash
python3 -m pip install -e ".[dev]"
```

## Quick Start

```python
from rx8_s1_canbus import Rx8VLinkerFS

with Rx8VLinkerFS(port="/dev/vlinker_fs") as adapter:
    adapter.start_diagnostic_session()
    rpm = adapter.read_pid("RPM")
    coolant = adapter.read_pid("ECT")

    print(rpm["decoded"], rpm["units"])
    print(coolant["decoded"], coolant["units"])
```

## Linux udev Symlink Example

Confirm the adapter attributes on your machine first:

```bash
udevadm info -a -n /dev/ttyUSB0 | less
```

Then create `/etc/udev/rules.d/99-vlinker-fs.rules` with values matching your adapter:

```udev
SUBSYSTEM=="tty", ATTRS{idVendor}=="VVVV", ATTRS{idProduct}=="PPPP", SYMLINK+="vlinker_fs", MODE="0660", GROUP="dialout"
```

## Safety Notes

- This package is intended for informed development, diagnostics, and bench testing.
- Control functions can affect engine and vehicle behavior. Do not use write or control services on a moving vehicle.
- OEM security access algorithms are intentionally not embedded; callers must provide the seed/key function.

## Release Checklist

1. Update project metadata in `pyproject.toml` for your actual GitHub and PyPI identity.
2. Review the `LICENSE` copyright holder/year text and adjust as needed.
3. Run tests and build artifacts:

   ```bash
   python3 -m pytest
   python3 -m build
   python3 -m twine check dist/*
   ```
