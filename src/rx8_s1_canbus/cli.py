"""Typer-based CLI utilities for RX-8 live CAN/PID monitoring."""

from __future__ import annotations

import queue
import time
from datetime import datetime
from typing import Any, Iterable, List, Optional, Sequence

import typer

from .constants import RX8_PIDS
from .vlinker_fs import Rx8VLinkerFS

DEFAULT_MONITOR_PIDS = ["RPM", "ECT", "VSS", "IAT"]

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    help="CLI utilities for Mazda RX-8 Series 1 CAN/PID monitoring via Vgate vLinker FS.",
)


def _normalize_filters(filters: Optional[Sequence[str]]) -> list[str]:
    return [value.strip().upper() for value in (filters or []) if value.strip()]


def _sample_haystack(sample: dict[str, Any]) -> str:
    pid = sample.get("pid")
    pid_text = f"0x{pid:04X}" if isinstance(pid, int) else ""
    name = str(sample.get("name", ""))
    return " ".join(part for part in (pid_text, name) if part).upper()


def sample_matches_filters(
    sample: dict[str, Any],
    include_filters: Optional[Sequence[str]] = None,
    exclude_filters: Optional[Sequence[str]] = None,
) -> bool:
    """Return True if a sample matches the requested include/exclude filters."""
    haystack = _sample_haystack(sample)
    includes = _normalize_filters(include_filters)
    excludes = _normalize_filters(exclude_filters)

    if includes and not any(term in haystack for term in includes):
        return False
    if excludes and any(term in haystack for term in excludes):
        return False
    return True


def format_sample(sample: dict[str, Any], *, show_timestamp: bool = True) -> str:
    """Render one CLI output line for a live PID sample."""
    parts: list[str] = []
    if show_timestamp:
        timestamp = float(sample.get("timestamp", time.time()))
        parts.append(datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S.%f"))

    pid = sample.get("pid")
    pid_text = f"0x{pid:04X}" if isinstance(pid, int) else "UNKNOWN"
    name = str(sample.get("name", "Unnamed PID"))

    if "error" in sample:
        parts.append(f"{pid_text} {name}: ERROR {sample['error']}")
        return " | ".join(parts)

    decoded = sample.get("decoded")
    if isinstance(decoded, (bytes, bytearray)):
        decoded_text = decoded.hex().upper()
    else:
        decoded_text = str(decoded)

    raw = sample.get("raw")
    raw_text = raw.hex().upper() if isinstance(raw, (bytes, bytearray)) else str(raw)
    units = str(sample.get("units") or "").strip()
    units_suffix = f" {units}" if units else ""
    rx_id = sample.get("rx_id")
    rx_text = f"0x{rx_id:03X}" if isinstance(rx_id, int) else str(rx_id)

    parts.append(
        f"{pid_text} {name}: {decoded_text}{units_suffix} [raw={raw_text} rx={rx_text}]"
    )
    return " | ".join(parts)


def format_can_sample(sample: dict[str, Any], *, show_timestamp: bool = True) -> str:
    """Render one CLI output line for a passive CAN sample."""
    parts: list[str] = []
    if show_timestamp:
        timestamp = float(sample.get("timestamp", time.time()))
        parts.append(datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S.%f"))

    can_id = sample.get("id")
    can_id_text = f"0x{can_id:03X}" if isinstance(can_id, int) else "UNKNOWN"
    name = str(sample.get("name", "Unnamed CAN Frame"))
    raw = sample.get("raw")
    raw_text = raw.hex().upper() if isinstance(raw, (bytes, bytearray)) else str(raw)
    decoded = sample.get("decoded")
    if isinstance(decoded, dict):
        details = ", ".join(
            f"{key}={value}"
            for key, value in decoded.items()
            if key not in {"id", "name", "raw"}
        )
    else:
        details = str(decoded)
    parts.append(f"{can_id_text} {name}: {details} [raw={raw_text}]")
    return " | ".join(parts)


def _iter_matching_samples(
    sample_queue: "queue.Queue[dict[str, Any]]",
    *,
    include_filters: Optional[Sequence[str]],
    exclude_filters: Optional[Sequence[str]],
    count: Optional[int],
    queue_timeout: float,
) -> Iterable[dict[str, Any]]:
    emitted = 0
    while True:
        sample = sample_queue.get(timeout=queue_timeout)
        if not sample_matches_filters(sample, include_filters, exclude_filters):
            continue
        yield sample
        emitted += 1
        if count is not None and emitted >= count:
            break


@app.command("monitor")
def monitor(
    pids: List[str] = typer.Argument(
        None,
        help="PID aliases or 0xNNNN identifiers to poll. Defaults to RPM ECT VSS IAT.",
    ),
    include: List[str] = typer.Option(
        None,
        "--include",
        "-i",
        help="Only display samples whose PID or name contains one of these filters.",
    ),
    exclude: List[str] = typer.Option(
        None,
        "--exclude",
        "-x",
        help="Suppress samples whose PID or name contains one of these filters.",
    ),
    port: str = typer.Option("/dev/ttyUSB0", help="Serial device path for the vLinker FS."),
    baudrate: Optional[int] = typer.Option(None, help="Force a serial baudrate instead of auto-detecting."),
    bus: str = typer.Option("HS", help="CAN bus selection: HS or MS."),
    interval: float = typer.Option(0.25, help="Polling interval in seconds between PID sweeps."),
    request_timeout_ms: int = typer.Option(
        150,
        min=1,
        help="Adapter/ECU request timeout in milliseconds for each PID read.",
    ),
    count: Optional[int] = typer.Option(None, help="Stop after displaying this many matching samples."),
    session: bool = typer.Option(True, "--session/--no-session", help="Start a diagnostic session before polling."),
    continue_on_error: bool = typer.Option(
        True,
        "--continue-on-error/--stop-on-error",
        help="Continue live polling when a PID read fails.",
    ),
    show_timestamp: bool = typer.Option(
        True,
        "--timestamp/--no-timestamp",
        help="Display timestamps in monitor output.",
    ),
) -> None:
    """Connect to the adapter and display live RX-8 PID data."""
    requested_pids = pids or list(DEFAULT_MONITOR_PIDS)
    selected_bus = bus.strip().upper()
    if selected_bus not in {"HS", "MS"}:
        raise typer.BadParameter("bus must be HS or MS")

    with Rx8VLinkerFS(port=port, baudrate=baudrate, connect_immediately=True) as adapter:
        if selected_bus != "HS":
            adapter.switch_bus(selected_bus)
        if session:
            adapter.start_diagnostic_session()

        typer.echo(
            f"Connected to {port} on {selected_bus}-CAN; monitoring {', '.join(str(pid) for pid in requested_pids)}"
        )

        sample_queue = adapter.get_live_data(
            requested_pids,
            poll_interval=interval,
            continue_on_error=continue_on_error,
            request_timeout_ms=request_timeout_ms,
        )

        try:
            for sample in _iter_matching_samples(
                sample_queue,
                include_filters=include,
                exclude_filters=exclude,
                count=count,
                queue_timeout=max(1.0, interval + 0.5),
            ):
                typer.echo(format_sample(sample, show_timestamp=show_timestamp))
        except queue.Empty as exc:
            raise typer.Exit(code=1) from exc
        except KeyboardInterrupt:
            typer.echo("Stopping monitor.")
        finally:
            adapter.stop_live_data()


@app.command("list-pids")
def list_pids(
    include: List[str] = typer.Option(
        None,
        "--include",
        "-i",
        help="Only display PID definitions whose PID or name contains one of these filters.",
    ),
    exclude: List[str] = typer.Option(
        None,
        "--exclude",
        "-x",
        help="Suppress PID definitions whose PID or name contains one of these filters.",
    ),
) -> None:
    """List built-in RX-8 PID definitions with optional filtering."""
    for pid, definition in sorted(RX8_PIDS.items()):
        sample = {"pid": pid, "name": definition.name}
        if not sample_matches_filters(sample, include, exclude):
            continue
        units = f" [{definition.units}]" if definition.units else ""
        typer.echo(f"0x{pid:04X} {definition.name}{units}")


@app.command("sniff")
def sniff(
    can_ids: List[str] = typer.Argument(
        None,
        help="CAN IDs to decode, as aliases like 0x201 or decimal IDs. Defaults to all known RX-8 broadcast frames.",
    ),
    port: str = typer.Option("/dev/ttyUSB0", help="Serial device path for the vLinker FS."),
    baudrate: Optional[int] = typer.Option(None, help="Force a serial baudrate instead of auto-detecting."),
    bus: str = typer.Option("HS", help="CAN bus selection: HS or MS."),
    count: Optional[int] = typer.Option(None, help="Stop after displaying this many matching frames."),
    show_timestamp: bool = typer.Option(
        True,
        "--timestamp/--no-timestamp",
        help="Display timestamps in sniff output.",
    ),
) -> None:
    """Passively listen for and decode known RX-8 CAN broadcast frames."""
    selected_bus = bus.strip().upper()
    if selected_bus not in {"HS", "MS"}:
        raise typer.BadParameter("bus must be HS or MS")

    requested_ids = [int(value, 0) for value in can_ids] if can_ids else None

    with Rx8VLinkerFS(port=port, baudrate=baudrate, connect_immediately=True) as adapter:
        if selected_bus != "HS":
            adapter.switch_bus(selected_bus)

        if requested_ids:
            label = ", ".join(f"0x{can_id:03X}" for can_id in requested_ids)
        else:
            label = "all known RX-8 CAN IDs"
        typer.echo(f"Connected to {port} on {selected_bus}-CAN; passively sniffing {label}")

        sample_queue = adapter.get_passive_can_data(requested_ids)
        emitted = 0
        try:
            while True:
                sample = sample_queue.get(timeout=2.0)
                if "error" in sample:
                    raise typer.Exit(code=1)
                typer.echo(format_can_sample(sample, show_timestamp=show_timestamp))
                emitted += 1
                if count is not None and emitted >= count:
                    break
        except queue.Empty as exc:
            raise typer.Exit(code=1) from exc
        except KeyboardInterrupt:
            typer.echo("Stopping sniff.")
        finally:
            adapter.stop_passive_can_data()


def main() -> None:
    """Console entry point for the RX-8 CAN bus CLI."""
    app()
