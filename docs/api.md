# API Reference

## Top-Level Package Exports

The `rx8_s1_canbus` package exports the following public interfaces from `src/rx8_s1_canbus/__init__.py`:

- `Rx8VLinkerFS`
- `Rx8CanError`
- `AdapterConnectionError`
- `AdapterCommandError`
- `NoDataError`
- `BufferFullError`
- `BusBusyError`
- `NegativeResponseError`
- `PidDefinition`
- `CanIdDefinition`
- `BytesLike`
- `cli_main`
- `cli_app`
- `DEFAULT_TX_ID`
- `DEFAULT_RX_ID`
- `DEFAULT_HS_PROTOCOL`
- `DEFAULT_MS_PROTOCOL`
- `DEFAULT_HS_RAW_PROTOCOL`
- `DEFAULT_MS_RAW_PROTOCOL`
- `BAUD_CANDIDATES`
- `NRC_DESCRIPTIONS`
- `RX8_PIDS`
- `RX8_PID_ALIASES`
- `RX8_CAN_IDS`

## Module: `rx8_s1_canbus.constants`

### Transport and protocol defaults

- `DEFAULT_TX_ID`: default ECU transmit CAN identifier (`0x7E0`)
- `DEFAULT_RX_ID`: default ECU receive CAN identifier (`0x7E8`)
- `DEFAULT_HS_PROTOCOL`: STN high-speed CAN protocol preset
- `DEFAULT_MS_PROTOCOL`: STN medium-speed CAN protocol preset
- `DEFAULT_HS_RAW_PROTOCOL`: STN raw high-speed CAN preset
- `DEFAULT_MS_RAW_PROTOCOL`: STN raw medium-speed CAN preset
- `BAUD_CANDIDATES`: serial baud rates probed during adapter auto-detection

### RX-8 definition tables

- `NRC_DESCRIPTIONS`: negative-response-code lookup table
- `RX8_PIDS`: built-in RX-8 PID/DID definition table
- `RX8_PID_ALIASES`: human-friendly PID aliases such as `RPM`, `ECT`, and `MAF`
- `RX8_CAN_IDS`: known direct CAN broadcast frame definitions

## Module: `rx8_s1_canbus.models`

### `BytesLike`

Union alias accepted by request, control, and raw-frame helpers.

### `PidDefinition`

Dataclass describing an RX-8 diagnostic PID or DID.

Fields:

- `pid`
- `name`
- `supported_sids`
- `units`
- `decoder`
- `note`

### `CanIdDefinition`

Dataclass describing a known RX-8 broadcast CAN frame.

Fields:

- `arbitration_id`
- `name`
- `length`
- `description`

## Module: `rx8_s1_canbus.exceptions`

### Exception hierarchy

- `Rx8CanError` — base package exception
  - `AdapterConnectionError`
  - `AdapterCommandError`
  - `NoDataError`
  - `BufferFullError`
  - `BusBusyError`
  - `NegativeResponseError`

### `NegativeResponseError`

Raised when the ECU responds with service `0x7F`.

Additional attributes:

- `service_id`
- `nrc`

## Module: `rx8_s1_canbus.vlinker_fs`

### `Rx8VLinkerFS`

Primary adapter interface for serial connection management, session handling, PID reads, PID control, live polling, and raw CAN support.

### Constructor

```python
Rx8VLinkerFS(
    port: str = "/dev/ttyUSB0",
    baudrate: int | None = None,
    tx_id: int = DEFAULT_TX_ID,
    rx_id: int = DEFAULT_RX_ID,
    timeout: float = 0.35,
    write_timeout: float = 0.35,
    logger: logging.Logger | None = None,
    connect_immediately: bool = True,
)
```

### Key methods

#### Connection and session control

- `connect()`
- `close()`
- `switch_bus(target: str)`
- `start_diagnostic_session(session: int = 0x87)`
- `tester_present(subfunction: int = 0x00)`
- `disable_continuous_dtcs()`
- `security_access(seed_key_func, request_seed_level=0x01, send_key_level=0x02)`

#### PID and live-data operations

- `resolve_pid(pid_or_alias)`
- `read_pid(pid_or_alias)`
- `control_pid(pid_or_alias, control_data, control_subfunction=0x07)`
- `release_pid_control(pid_or_alias)`
- `get_live_data(pid_list, poll_interval=0.10, callback=None, continue_on_error=True)`
- `stop_live_data(timeout=1.0)`

#### Raw CAN helpers

- `send_can_frame(arb_id, data)`
- `decode_known_can_frame(arbitration_id, data)`

#### Metadata helpers

- `available_pids()`
- `available_can_ids()`

## Module: `rx8_s1_canbus.cli`

### Commands

#### `rx8-canbus monitor`

Connects to the adapter, optionally starts a diagnostic session, polls one or more PIDs, and prints formatted live data.

Important options:

- positional PID arguments such as `RPM`, `ECT`, or `0x000C`
- `--port`
- `--baudrate`
- `--bus`
- `--interval`
- `--count`
- `--include` / `-i`
- `--exclude` / `-x`
- `--session/--no-session`
- `--continue-on-error/--stop-on-error`
- `--timestamp/--no-timestamp`

#### `rx8-canbus list-pids`

Lists the built-in RX-8 PID definitions and supports the same `--include` / `--exclude` filtering model.

## Example

```python
from rx8_s1_canbus import Rx8VLinkerFS

with Rx8VLinkerFS(port="/dev/vlinker_fs") as adapter:
    adapter.start_diagnostic_session()
    sample = adapter.read_pid("RPM")
    print(sample["decoded"], sample["units"])
```

