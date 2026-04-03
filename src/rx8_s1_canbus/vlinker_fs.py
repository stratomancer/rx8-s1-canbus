"""
vlinker_fs.py

Example udev rule for a persistent adapter symlink on Linux.
Confirm the USB attributes on your machine first with:
    udevadm info -a -n /dev/ttyUSB0 | less

Then create /etc/udev/rules.d/99-vlinker-fs.rules with something like:
    SUBSYSTEM=="tty", ATTRS{idVendor}=="VVVV", ATTRS{idProduct}=="PPPP", SYMLINK+="vlinker_fs", MODE="0660", GROUP="dialout"

Production-oriented Mazda RX-8 Series 1 CAN/KWP2000 helper for Vgate vLinker FS on Linux.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union

import serial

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


def _u16_be(data: Sequence[int]) -> int:
    return (data[0] << 8) | data[1]


def _bool(value: int) -> bool:
    return bool(value)


class Rx8VLinkerFS:
    """
    Monitor and control a 2004 Mazda RX-8 Series 1 through a Vgate vLinker FS.

    This class intentionally uses pyserial directly instead of python-obd because the
    RX-8 uses a Ford-flavored KWP2000-over-CAN stack, and practical control work
    often requires explicit AT/ST command handling, CAN bus selection, and custom
    message framing.
    """

    DEFAULT_TX_ID = DEFAULT_TX_ID
    DEFAULT_RX_ID = DEFAULT_RX_ID
    DEFAULT_HS_PROTOCOL = DEFAULT_HS_PROTOCOL
    DEFAULT_MS_PROTOCOL = DEFAULT_MS_PROTOCOL
    DEFAULT_HS_RAW_PROTOCOL = DEFAULT_HS_RAW_PROTOCOL
    DEFAULT_MS_RAW_PROTOCOL = DEFAULT_MS_RAW_PROTOCOL
    BAUD_CANDIDATES = BAUD_CANDIDATES

    NRC_DESCRIPTIONS: Dict[int, str] = NRC_DESCRIPTIONS
    RX8_PIDS: Dict[int, PidDefinition] = RX8_PIDS
    RX8_PID_ALIASES: Dict[str, int] = RX8_PID_ALIASES
    RX8_CAN_IDS: Dict[int, CanIdDefinition] = RX8_CAN_IDS

    def __init__(
        self,
        port: str = "/dev/ttyUSB0",
        baudrate: Optional[int] = None,
        tx_id: int = DEFAULT_TX_ID,
        rx_id: int = DEFAULT_RX_ID,
        timeout: float = 0.35,
        write_timeout: float = 0.35,
        logger: Optional[logging.Logger] = None,
        connect_immediately: bool = True,
    ) -> None:
        self.port = port
        self.timeout = timeout
        self.write_timeout = write_timeout
        self.tx_id = tx_id
        self.rx_id = rx_id
        self.logger = logger or logging.getLogger(f"{__name__}.{self.__class__.__name__}")
        if not self.logger.handlers:
            self.logger.addHandler(logging.NullHandler())
        self.serial_baudrate = baudrate
        self.serial: Optional[serial.Serial] = None
        self.current_bus: Optional[str] = None
        self.current_protocol: Optional[int] = None
        self._current_header: Optional[int] = None
        self._current_receive_filter: Optional[int] = None
        self._current_request_timeout_ms: Optional[int] = None
        self._poll_thread: Optional[threading.Thread] = None
        self._poll_stop_event = threading.Event()
        self._poll_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._passive_thread: Optional[threading.Thread] = None
        self._passive_stop_event = threading.Event()
        self._passive_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._serial_lock = threading.RLock()

        if connect_immediately:
            self.connect()

    # ---------------------------------------------------------------------
    # Public connection management
    # ---------------------------------------------------------------------

    def connect(self) -> None:
        """Open the serial port, auto-detect the adapter baud rate, and initialize it."""
        if self.serial and self.serial.is_open:
            return

        if self.serial_baudrate is None:
            self.serial_baudrate = self._detect_serial_baud()

        try:
            self.serial = serial.Serial(
                port=self.port,
                baudrate=self.serial_baudrate,
                timeout=self.timeout,
                write_timeout=self.write_timeout,
                exclusive=True,
            )
        except serial.SerialException as exc:
            raise AdapterConnectionError(f"Failed to open {self.port}: {exc}") from exc

        try:
            self._initialize_adapter()
            self.switch_bus("HS")
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        """Stop background polling and close the serial port."""
        self.stop_live_data()
        self.stop_passive_can_data()

        if self.serial is not None:
            try:
                if self.serial.is_open:
                    self.serial.close()
            finally:
                self.serial = None

    def __enter__(self) -> "Rx8VLinkerFS":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # ---------------------------------------------------------------------
    # Bus and session control
    # ---------------------------------------------------------------------

    def switch_bus(self, target: str) -> None:
        """
        Switch between HS-CAN and MS-CAN on the vLinker FS.

        The vLinker FS exposes electronic switching internally. In practice the safest
        generic way to drive that from code is to select the corresponding STN CAN
        protocol preset rather than relying on a human-operated physical toggle switch.
        """
        bus = target.strip().upper()
        if bus not in {"HS", "MS"}:
            raise ValueError("target must be 'HS' or 'MS'")

        protocol = self.DEFAULT_HS_PROTOCOL if bus == "HS" else self.DEFAULT_MS_PROTOCOL
        bitrate = 500_000 if bus == "HS" else 125_000

        if bus == "HS":
            self._send_at("ATSP6", expect_ok=True)
        else:
            self._send_at(f"STP {protocol:02d}", expect_ok=True)
            self._send_at(f"STPBR {bitrate}", expect_ok=True)
            self._send_at("STPO", expect_ok=False)
        self._send_at("ATCAF1", expect_ok=True)
        self._send_at(f"ATSH {self.tx_id:03X}", expect_ok=True)
        self._send_at(f"ATCRA {self.rx_id:03X}", expect_ok=True)

        self.current_bus = bus
        self.current_protocol = protocol
        self._current_header = self.tx_id
        self._current_receive_filter = self.rx_id

    def start_diagnostic_session(self, session: int = 0x87) -> Dict[str, Any]:
        """
        Start a diagnostic session.

        For the RX-8, 0x87 is the Ford-style ECU Adjustment / extended-style session
        commonly used before I/O control.
        """
        return self.send_diagnostic_request([0x10, session], expected_service=0x50)

    def tester_present(self, subfunction: int = 0x00) -> Dict[str, Any]:
        """Send a Tester Present keep-alive."""
        return self.send_diagnostic_request([0x3E, subfunction], expected_service=0x7E)

    def disable_continuous_dtcs(self) -> Dict[str, Any]:
        """Send the RX-8-specific DTC disable frame 0x85 0x02."""
        return self.send_diagnostic_request([0x85, 0x02], expected_service=0xC5)

    def security_access(
        self,
        seed_key_func: Callable[[bytes], BytesLike],
        request_seed_level: int = 0x01,
        send_key_level: int = 0x02,
    ) -> bool:
        """
        Perform security access using a caller-supplied seed->key callback.

        The OEM-specific seed-key algorithm is intentionally injected by the caller
        rather than hard-coded into this library.
        """
        seed_result = self.send_diagnostic_request(
            [0x27, request_seed_level],
            expected_service=0x67,
        )
        seed = bytes(seed_result["data"][1:])
        if seed and all(b == 0x00 for b in seed):
            return True

        key = bytes(seed_key_func(seed))
        key_result = self.send_diagnostic_request(
            [0x27, send_key_level, *key],
            expected_service=0x67,
        )
        return key_result["service"] == 0x67

    # ---------------------------------------------------------------------
    # PID read / control API
    # ---------------------------------------------------------------------

    def resolve_pid(self, pid_or_alias: Union[int, str]) -> int:
        """Resolve an integer PID or a human-readable alias."""
        if isinstance(pid_or_alias, int):
            return pid_or_alias
        alias = pid_or_alias.strip().upper()
        if alias.startswith("0X"):
            return int(alias, 16)
        if alias in self.RX8_PID_ALIASES:
            return self.RX8_PID_ALIASES[alias]
        raise KeyError(f"Unknown PID alias: {pid_or_alias}")

    def read_pid(self, pid_or_alias: Union[int, str]) -> Dict[str, Any]:
        """Read a single RX-8 PID with service 0x22."""
        pid = self.resolve_pid(pid_or_alias)
        result = self.send_diagnostic_request(
            [0x22, (pid >> 8) & 0xFF, pid & 0xFF],
            expected_service=0x62,
        )
        data = result["data"]
        if len(data) < 2:
            raise Rx8CanError(f"Malformed 0x62 response for PID 0x{pid:04X}: {data!r}")

        response_pid = (data[0] << 8) | data[1]
        if response_pid != pid:
            raise Rx8CanError(
                f"Response PID mismatch. Requested 0x{pid:04X}, received 0x{response_pid:04X}"
            )

        raw_payload = bytes(data[2:])
        decoded = self.decode_pid(pid, raw_payload)

        return {
            "timestamp": time.time(),
            "pid": pid,
            "name": self.RX8_PIDS.get(pid, PidDefinition(pid, f"0x{pid:04X}", tuple())).name,
            "raw": raw_payload,
            "decoded": decoded,
            "units": self.RX8_PIDS.get(pid, PidDefinition(pid, "", tuple())).units,
            "service": result["service"],
            "rx_id": result["rx_id"],
        }

    def control_pid(
        self,
        pid_or_alias: Union[int, str],
        control_data: BytesLike,
        control_subfunction: int = 0x07,
    ) -> Dict[str, Any]:
        """
        Issue service 0x2F InputOutputControlByIdentifier.

        The uploaded RX-8 notes indicate the PCM only permits many control operations
        when throttle is closed and the car is not moving or in gear.
        """
        pid = self.resolve_pid(pid_or_alias)
        payload = [
            0x2F,
            (pid >> 8) & 0xFF,
            pid & 0xFF,
            control_subfunction,
            *self._normalize_bytes(control_data),
        ]
        return self.send_diagnostic_request(payload, expected_service=0x6F)

    def release_pid_control(self, pid_or_alias: Union[int, str]) -> Dict[str, Any]:
        """Release a previously controlled 0x2F PID."""
        pid = self.resolve_pid(pid_or_alias)
        payload = [0x2F, (pid >> 8) & 0xFF, pid & 0xFF, 0x00]
        return self.send_diagnostic_request(payload, expected_service=0x6F)

    def get_live_data(
        self,
        pid_list: Sequence[Union[int, str]],
        poll_interval: float = 0.10,
        callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        continue_on_error: bool = True,
        request_timeout_ms: int = 150,
    ) -> "queue.Queue[Dict[str, Any]]":
        """
        Start a background polling loop and return a queue of decoded samples.

        Each queue item is a dictionary containing:
            timestamp, pid, name, raw, decoded, units, service, rx_id
        """
        if self._poll_thread and self._poll_thread.is_alive():
            raise RuntimeError("Live polling is already running.")

        resolved_pids = [self.resolve_pid(pid) for pid in pid_list]
        self._poll_stop_event.clear()
        self._poll_queue = queue.Queue()

        def _worker() -> None:
            while not self._poll_stop_event.is_set():
                for pid in resolved_pids:
                    if self._poll_stop_event.is_set():
                        break
                    try:
                        sample = self.read_pid_with_timeout(pid, timeout_ms=request_timeout_ms)
                        self._poll_queue.put(sample)
                        if callback is not None:
                            callback(sample)
                    except Exception as exc:  # noqa: BLE001
                        error_sample = {
                            "timestamp": time.time(),
                            "pid": pid,
                            "name": self.RX8_PIDS.get(pid, PidDefinition(pid, f"0x{pid:04X}", tuple())).name,
                            "error": str(exc),
                        }
                        if callback is not None:
                            callback(error_sample)
                        self._poll_queue.put(error_sample)
                        if not continue_on_error:
                            self._poll_stop_event.set()
                            break
                time.sleep(max(poll_interval, 0.0))

        self._poll_thread = threading.Thread(
            target=_worker,
            name="Rx8VLinkerLiveData",
            daemon=True,
        )
        self._poll_thread.start()
        return self._poll_queue

    def read_pid_with_timeout(self, pid_or_alias: Union[int, str], *, timeout_ms: int) -> Dict[str, Any]:
        """Read a single RX-8 PID with a caller-specified request timeout."""
        pid = self.resolve_pid(pid_or_alias)
        result = self.send_diagnostic_request(
            [0x22, (pid >> 8) & 0xFF, pid & 0xFF],
            expected_service=0x62,
            timeout_ms=timeout_ms,
        )
        data = result["data"]
        if len(data) < 2:
            raise Rx8CanError(f"Malformed 0x62 response for PID 0x{pid:04X}: {data!r}")

        response_pid = (data[0] << 8) | data[1]
        if response_pid != pid:
            raise Rx8CanError(
                f"Response PID mismatch. Requested 0x{pid:04X}, received 0x{response_pid:04X}"
            )

        raw_payload = bytes(data[2:])
        decoded = self.decode_pid(pid, raw_payload)

        return {
            "timestamp": time.time(),
            "pid": pid,
            "name": self.RX8_PIDS.get(pid, PidDefinition(pid, f"0x{pid:04X}", tuple())).name,
            "raw": raw_payload,
            "decoded": decoded,
            "units": self.RX8_PIDS.get(pid, PidDefinition(pid, "", tuple())).units,
            "service": result["service"],
            "rx_id": result["rx_id"],
        }

    def stop_live_data(self, timeout: float = 1.0) -> None:
        """Stop background live polling if it is running."""
        self._poll_stop_event.set()
        if self._poll_thread and self._poll_thread.is_alive():
            self._poll_thread.join(timeout=timeout)
        self._poll_thread = None

    def get_passive_can_data(
        self,
        can_ids: Optional[Sequence[int]] = None,
        callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> "queue.Queue[Dict[str, Any]]":
        """Start passive CAN monitoring and return a queue of decoded CAN frames."""
        if self._passive_thread and self._passive_thread.is_alive():
            raise RuntimeError("Passive CAN monitoring is already running.")

        allowed_ids = set(can_ids or self.RX8_CAN_IDS.keys())
        self._passive_stop_event.clear()
        self._passive_queue = queue.Queue()

        def _worker() -> None:
            try:
                if self.serial is None or not self.serial.is_open:
                    self._passive_queue.put({"timestamp": time.time(), "error": "Serial port is not open."})
                    return

                with self._serial_lock:
                    # Reconfigure the adapter into a minimal passive-monitor setup.
                    # This mirrors the direct serial probe that successfully showed
                    # broadcast traffic from the vehicle.
                    self._send_at("ATZ", expect_ok=False, timeout=1.5)
                    time.sleep(0.40)
                    self._send_at("ATE0", expect_ok=True)
                    self._send_at("ATL0", expect_ok=True)
                    self._send_at("ATS0", expect_ok=True)
                    self._send_at("ATH1", expect_ok=True)
                    self._send_at("ATAL", expect_ok=True)
                    if self.current_bus == "MS":
                        self._send_at(f"STP {self.DEFAULT_MS_PROTOCOL:02d}", expect_ok=True)
                        self._send_at("STPO", expect_ok=False)
                    else:
                        self._send_at("ATSP6", expect_ok=True)
                    self._send_at("ATCRA", expect_ok=True)

                    self.serial.write(b"ATMA\r")
                    self.serial.flush()

                    buffer = ""
                    while not self._passive_stop_event.is_set():
                        time.sleep(0.05)
                        chunk = self.serial.read_all()
                        if not chunk:
                            continue

                        buffer += chunk.decode("ascii", errors="ignore")
                        lines = re.split(r"[\r\n]+", buffer)
                        buffer = lines.pop() if lines else ""

                        for line in lines:
                            cleaned = line.strip()
                            if not cleaned or cleaned in {"ATMA", "OK", "STOPPED", ">"}:
                                continue

                            frames = self._extract_can_frames([cleaned])
                            for arbitration_id, data in frames:
                                if arbitration_id is None or arbitration_id not in allowed_ids:
                                    continue

                                try:
                                    decoded = self.decode_known_can_frame(arbitration_id, data)
                                except Exception:
                                    continue

                                sample = {
                                    "timestamp": time.time(),
                                    "id": arbitration_id,
                                    "name": decoded.get("name", f"0x{arbitration_id:03X}"),
                                    "raw": bytes(data),
                                    "decoded": decoded,
                                }
                                self._passive_queue.put(sample)
                                if callback is not None:
                                    callback(sample)

                    self.serial.write(b"\r")
                    self.serial.flush()
                    time.sleep(0.1)
                    self.serial.read_all()

                    # Restore the diagnostic-oriented adapter configuration so the
                    # same connection can continue to be used afterwards.
                    self._initialize_adapter()
                    if self.current_bus is not None:
                        self.switch_bus(self.current_bus)
            except Exception as exc:  # noqa: BLE001
                self._passive_queue.put({"timestamp": time.time(), "error": str(exc)})

        self._passive_thread = threading.Thread(
            target=_worker,
            name="Rx8VLinkerPassiveCan",
            daemon=True,
        )
        self._passive_thread.start()
        return self._passive_queue

    def stop_passive_can_data(self, timeout: float = 1.0) -> None:
        """Stop passive CAN monitoring if it is running."""
        self._passive_stop_event.set()
        if self._passive_thread and self._passive_thread.is_alive():
            self._passive_thread.join(timeout=timeout)
        self._passive_thread = None

    # ---------------------------------------------------------------------
    # Raw CAN frame support
    # ---------------------------------------------------------------------

    def send_can_frame(self, arb_id: int, data: BytesLike) -> None:
        """
        Inject a raw CAN frame for testing or cluster simulation.

        This temporarily switches the adapter into raw CAN mode for the currently
        selected bus, transmits the frame, and restores the diagnostic CAN preset.
        """
        if self.current_bus is None:
            raise AdapterConnectionError("No active CAN bus selected.")

        payload = self._normalize_bytes(data)
        if len(payload) > 8:
            raise ValueError("Raw CAN frames are limited to 8 data bytes.")

        restore_protocol = self.current_protocol
        raw_protocol = (
            self.DEFAULT_HS_RAW_PROTOCOL if self.current_bus == "HS" else self.DEFAULT_MS_RAW_PROTOCOL
        )

        self._send_at(f"STP {raw_protocol:02d}", expect_ok=True)
        self._send_at("STPO", expect_ok=False)
        self._send_at("ATCAF0", expect_ok=True)
        self._send_at(f"ATSH {arb_id:03X}" if arb_id <= 0x7FF else f"ATSH {arb_id:08X}", expect_ok=True)
        self._send_obd_hex(payload, timeout=max(self.timeout, 0.2))

        if restore_protocol is not None:
            self._send_at(f"STP {restore_protocol:02d}", expect_ok=True)
            self._send_at("STPO", expect_ok=False)
            self._send_at("ATCAF1", expect_ok=True)
            self._send_at(f"ATSH {self.tx_id:03X}", expect_ok=True)
            self._send_at(f"ATCRA {self.rx_id:03X}", expect_ok=True)

    def decode_known_can_frame(self, arbitration_id: int, data: BytesLike) -> Dict[str, Any]:
        """Decode one of the known RX-8 direct CAN broadcasts."""
        payload = bytes(self._normalize_bytes(data))

        if arbitration_id == 0x201:
            if len(payload) < 6:
                raise ValueError("CAN 0x201 requires at least 6 bytes.")
            raw_rpm = _u16_be(payload[0:2])
            raw_speed = _u16_be(payload[4:6])
            return {
                "id": arbitration_id,
                "name": self.RX8_CAN_IDS[arbitration_id].name,
                "rpm_cluster": raw_rpm / 3.85,
                "rpm_alt_div4": raw_rpm / 4.0,
                "speed_kmh": (raw_speed - 10000) / 100.0,
                "raw_rpm": raw_rpm,
                "raw_speed": raw_speed,
            }

        if arbitration_id == 0x420:
            if len(payload) < 7:
                raise ValueError("CAN 0x420 requires 7 bytes.")
            return {
                "id": arbitration_id,
                "name": self.RX8_CAN_IDS[arbitration_id].name,
                "coolant_c": payload[0] - 40,
                "oil_pressure_present": _bool(payload[4] & 0x01),
                "check_engine_light": _bool(payload[5] & 0x40),
                "oil_level_light": _bool(payload[6] & 0x80),
                "battery_warning": _bool(payload[6] & 0x40),
                "coolant_level_warning": _bool(payload[6] & 0x04),
            }

        if arbitration_id == 0x212:
            if len(payload) < 6:
                raise ValueError("CAN 0x212 requires 6 bytes.")
            return {
                "id": arbitration_id,
                "name": self.RX8_CAN_IDS[arbitration_id].name,
                "dsc_off": _bool(payload[3] & 0x04),
                "brake_system_warning": _bool(payload[4] & 0x40),
                "abs_warning": _bool(payload[4] & 0x08),
                "traction_control_active": _bool(payload[5] & 0x20),
                "traction_control_on": _bool(payload[5] & 0x10),
            }

        if arbitration_id == 0x300:
            if len(payload) < 1:
                raise ValueError("CAN 0x300 requires 1 byte.")
            return {
                "id": arbitration_id,
                "name": self.RX8_CAN_IDS[arbitration_id].name,
                "eps_warning": _bool(payload[0] & 0x80),
            }

        if arbitration_id == 0x650:
            if len(payload) < 1:
                raise ValueError("CAN 0x650 requires 1 byte.")
            return {
                "id": arbitration_id,
                "name": self.RX8_CAN_IDS[arbitration_id].name,
                "cruise_main": _bool(payload[0] & 0x80),
                "cruise_active": _bool(payload[0] & 0x40),
            }

        return {
            "id": arbitration_id,
            "name": self.RX8_CAN_IDS.get(
                arbitration_id,
                CanIdDefinition(arbitration_id, f"0x{arbitration_id:03X}", len(payload), "Unknown"),
            ).name,
            "raw": payload,
        }

    # ---------------------------------------------------------------------
    # Core request/response path
    # ---------------------------------------------------------------------

    def send_diagnostic_request(
        self,
        payload: BytesLike,
        *,
        tx_id: Optional[int] = None,
        rx_id: Optional[int] = None,
        expected_service: Optional[int] = None,
        timeout_ms: int = 150,
    ) -> Dict[str, Any]:
        """Send one diagnostic request and return a decoded response envelope."""
        tx = self.tx_id if tx_id is None else tx_id
        rx = self.rx_id if rx_id is None else rx_id

        with self._serial_lock:
            self._set_header_and_filter(tx, rx)
            self._send_at(f"STPTO {timeout_ms}", expect_ok=True)

            lines = self._send_obd_hex(payload, timeout=max(self.timeout, timeout_ms / 1000.0 + 0.2))
            if any("NO DATA" in line for line in lines):
                raise NoDataError("ECU returned NO DATA.")
            if any("BUFFER FULL" in line for line in lines):
                raise BufferFullError("Adapter receive buffer filled before completion.")
            if any("BUS BUSY" in line for line in lines):
                raise BusBusyError("CAN bus was busy and the message could not be sent in time.")

            frames = self._extract_can_frames(lines)
            if not frames:
                raise Rx8CanError(f"No CAN frames could be parsed from adapter response: {lines!r}")

            isotp_payload = self._reassemble_isotp(frames)
            if not isotp_payload:
                raise Rx8CanError(f"Failed to reassemble ISO-TP payload from frames: {frames!r}")

            if isotp_payload[0] == 0x7F:
                service_id = isotp_payload[1] if len(isotp_payload) > 1 else 0x00
                nrc = isotp_payload[2] if len(isotp_payload) > 2 else 0x00
                desc = self.NRC_DESCRIPTIONS.get(nrc, "Unknown negative response")
                raise NegativeResponseError(
                    service_id,
                    nrc,
                    f"Negative response to 0x{service_id:02X}: NRC 0x{nrc:02X} ({desc})",
                )

            if expected_service is not None and isotp_payload[0] != expected_service:
                raise Rx8CanError(
                    f"Unexpected positive response service 0x{isotp_payload[0]:02X}, "
                    f"expected 0x{expected_service:02X}"
                )

            return {
                "service": isotp_payload[0],
                "data": bytes(isotp_payload[1:]),
                "raw_payload": bytes(isotp_payload),
                "raw_frames": frames,
                "rx_id": rx,
            }

    # ---------------------------------------------------------------------
    # PID decoders
    # ---------------------------------------------------------------------

    def decode_pid(self, pid: int, raw: bytes) -> Any:
        """Decode a PID using the built-in decoder table."""
        definition = self.RX8_PIDS.get(pid)
        if definition is None or definition.decoder is None:
            return raw

        decoder = getattr(self, f"_decode_{definition.decoder}", None)
        if decoder is None:
            return raw
        return decoder(raw)

    @staticmethod
    def _decode_u8(raw: bytes) -> int:
        return raw[0]

    @staticmethod
    def _decode_u16(raw: bytes) -> int:
        return _u16_be(raw[0:2])

    @staticmethod
    def _decode_bool_byte(raw: bytes) -> bool:
        return raw[0] != 0

    @staticmethod
    def _decode_ascii(raw: bytes) -> str:
        return raw.decode("ascii", errors="replace").strip("\x00 ")

    @staticmethod
    def _decode_percent_u8(raw: bytes) -> float:
        return (raw[0] * 100.0) / 255.0

    @staticmethod
    def _decode_u16_percent_max255(raw: bytes) -> float:
        return (_u16_be(raw[0:2]) * 100.0) / 255.0

    @staticmethod
    def _decode_fuel_trim(raw: bytes) -> float:
        return ((raw[0] - 128) * 100.0) / 128.0

    @staticmethod
    def _decode_temp_c_minus_40(raw: bytes) -> int:
        return raw[0] - 40

    @staticmethod
    def _decode_temp_u16_minus_40(raw: bytes) -> float:
        return (_u16_be(raw[0:2]) / 10.0) - 40.0

    @staticmethod
    def _decode_rpm_u16_div4(raw: bytes) -> float:
        return _u16_be(raw[0:2]) / 4.0

    @staticmethod
    def _decode_timing_advance(raw: bytes) -> float:
        return raw[0] / 2.0 - 64.0

    @staticmethod
    def _decode_maf_u16_div100(raw: bytes) -> float:
        return _u16_be(raw[0:2]) / 100.0

    @staticmethod
    def _decode_mv_u16_div1000(raw: bytes) -> float:
        return _u16_be(raw[0:2]) / 1000.0

    @staticmethod
    def _decode_tp_percent_quarter(raw: bytes) -> float:
        if len(raw) >= 2:
            return _u16_be(raw[0:2]) * 0.25
        return raw[0] * 0.25

    # ---------------------------------------------------------------------
    # Internal serial helpers
    # ---------------------------------------------------------------------

    def _detect_serial_baud(self) -> int:
        """Probe common USB-UART baud rates until the adapter answers sanely."""
        errors: List[str] = []

        for candidate in self.BAUD_CANDIDATES:
            probe: Optional[serial.Serial] = None
            try:
                probe = serial.Serial(
                    port=self.port,
                    baudrate=candidate,
                    timeout=0.20,
                    write_timeout=0.20,
                    exclusive=True,
                )
                probe.reset_input_buffer()
                probe.reset_output_buffer()
                probe.write(b"\rSTI\rAT@1\rATI\r")
                probe.flush()

                deadline = time.time() + 1.0
                data = bytearray()
                while time.time() < deadline:
                    chunk = probe.read(256)
                    if chunk:
                        data.extend(chunk)
                        text = data.decode("ascii", errors="ignore").upper()
                        if b">" in data and any(
                            token in text for token in ("ELM", "OBDLINK", "STN", "VLINKER", "OBDII")
                        ):
                            break

                text = data.decode("ascii", errors="ignore").upper()
                if any(token in text for token in ("ELM", "OBDLINK", "STN", "VLINKER", "OBDII")):
                    if probe.is_open:
                        probe.close()
                    return candidate
            except serial.SerialException as exc:
                errors.append(f"{candidate}: {exc}")
            finally:
                if probe is not None and probe.is_open:
                    probe.close()

        raise AdapterConnectionError(
            f"Unable to detect the vLinker FS baud rate on {self.port}. Tried {self.BAUD_CANDIDATES}. "
            f"Errors: {errors}"
        )

    def _initialize_adapter(self) -> None:
        """Run the one-time adapter configuration sequence."""
        self._send_at("ATZ", expect_ok=False, timeout=1.5)
        time.sleep(0.40)
        self._send_at("ATE0", expect_ok=True)
        self._send_at("ATL0", expect_ok=True)
        self._send_at("ATS0", expect_ok=True)
        self._send_at("ATH1", expect_ok=True)
        self._send_at("ATAL", expect_ok=True)
        self._send_at("ATAT1", expect_ok=True)
        self._send_at("ATCAF1", expect_ok=True)
        self._send_at("STCSEGR 1", expect_ok=True)
        self._send_at("STCSEGT 1", expect_ok=True)
        self._send_at("STPTOT 300", expect_ok=True)
        self._send_at("STPTO 150", expect_ok=True)
        self._current_request_timeout_ms = 150
        self._send_at("STPTRQ 0", expect_ok=True)

    def _set_header_and_filter(self, tx_id: int, rx_id: int) -> None:
        """Update transmit header and receive filter only when needed."""
        if self._current_header != tx_id:
            self._send_at(f"ATSH {tx_id:03X}" if tx_id <= 0x7FF else f"ATSH {tx_id:08X}", expect_ok=True)
            self._current_header = tx_id
        if self._current_receive_filter != rx_id:
            self._send_at(f"ATCRA {rx_id:03X}" if rx_id <= 0x7FF else f"ATCRA {rx_id:08X}", expect_ok=True)
            self._current_receive_filter = rx_id

    def _send_obd_hex(self, payload: BytesLike, timeout: float) -> List[str]:
        """Send an ASCII hex OBD payload through the adapter and collect response lines."""
        hex_payload = "".join(f"{byte:02X}" for byte in self._normalize_bytes(payload))
        return self._send_at(hex_payload, expect_ok=False, timeout=timeout)

    def _send_at(self, command: str, expect_ok: bool, timeout: Optional[float] = None) -> List[str]:
        """Send one AT/ST or OBD command and return cleaned response lines."""
        if self.serial is None or not self.serial.is_open:
            raise AdapterConnectionError("Serial port is not open.")

        effective_timeout = self.timeout if timeout is None else timeout
        with self._serial_lock:
            self.serial.reset_input_buffer()
            self.serial.reset_output_buffer()
            wire = f"{command}\r".encode("ascii")
            self.serial.write(wire)
            self.serial.flush()

            response = self._read_until_prompt(effective_timeout)
            lines = self._clean_adapter_output(command, response)

            if any(line == "?" for line in lines):
                raise AdapterCommandError(f"Adapter rejected command: {command}")

            if expect_ok and not any(line == "OK" for line in lines):
                raise AdapterCommandError(f"Expected OK after {command}, got: {lines!r}")

            return lines

    def _read_until_prompt(self, timeout: float) -> str:
        """Read adapter output until the '>' prompt or timeout."""
        if self.serial is None:
            raise AdapterConnectionError("Serial port is not open.")

        deadline = time.time() + timeout
        data = bytearray()

        while time.time() < deadline:
            chunk = self.serial.read(1024)
            if chunk:
                data.extend(chunk)
                if b">" in data:
                    break
            else:
                time.sleep(0.005)

        return data.decode("ascii", errors="ignore")

    @staticmethod
    def _clean_adapter_output(command: str, response: str) -> List[str]:
        """Normalize raw adapter output into a list of meaningful lines."""
        prompt_free = response.replace(">", "")
        parts = [line.strip() for line in re.split(r"[\r\n]+", prompt_free) if line.strip()]
        cleaned: List[str] = []

        normalized_command = command.replace(" ", "").upper()

        for part in parts:
            upper = part.replace(" ", "").upper()
            if upper == normalized_command:
                continue
            cleaned.append(part.strip())

        return cleaned

    @staticmethod
    def _normalize_bytes(data: BytesLike) -> List[int]:
        """Normalize bytes-like input into a list of integers."""
        if isinstance(data, (bytes, bytearray)):
            return list(data)
        return [int(value) & 0xFF for value in data]

    @staticmethod
    def _extract_can_frames(lines: Sequence[str]) -> List[Tuple[Optional[int], List[int]]]:
        """
        Parse CAN frames out of adapter response lines.

        Expected canonical form with ATH1 and ATS1:
            7E8 04 62 00 0C 1A F8
        """
        frames: List[Tuple[Optional[int], List[int]]] = []

        for raw_line in lines:
            line = raw_line.strip().upper()
            if line in {"OK", "SEARCHING...", "STOPPED"}:
                continue
            if any(token in line for token in ("NO DATA", "BUFFER FULL", "BUS BUSY", "UNABLE TO CONNECT")):
                continue

            tokens = re.findall(r"[0-9A-F]+", line)
            if not tokens:
                continue

            if len(tokens) == 1:
                token = tokens[0]
                if len(token) > 5 and len(token[3:]) % 2 == 0:
                    try:
                        header = int(token[:3], 16)
                        data_bytes = [int(token[index:index + 2], 16) for index in range(3, len(token), 2)]
                    except ValueError:
                        data_bytes = []
                    if data_bytes:
                        frames.append((header, data_bytes))
                        continue
                if len(token) > 10 and len(token[8:]) % 2 == 0:
                    try:
                        header = int(token[:8], 16)
                        data_bytes = [int(token[index:index + 2], 16) for index in range(8, len(token), 2)]
                    except ValueError:
                        data_bytes = []
                    if data_bytes:
                        frames.append((header, data_bytes))
                        continue

            header: Optional[int] = None
            data_tokens: List[str]

            if len(tokens[0]) in {3, 8} and len(tokens) >= 2:
                header = int(tokens[0], 16)
                data_tokens = tokens[1:]
            else:
                data_tokens = tokens

            try:
                data_bytes = [int(token, 16) for token in data_tokens if len(token) <= 2]
            except ValueError:
                continue

            if data_bytes:
                frames.append((header, data_bytes))

        return frames

    @staticmethod
    def _reassemble_isotp(frames: Sequence[Tuple[Optional[int], List[int]]]) -> List[int]:
        """Reassemble a positive or negative ISO-TP response from parsed frames."""
        if not frames:
            return []

        first_header, first = frames[0]
        if not first:
            return []

        pci = first[0]
        frame_type = (pci >> 4) & 0x0F

        if frame_type == 0x0:
            payload_len = pci & 0x0F
            return first[1:1 + payload_len]

        if frame_type == 0x1:
            total_len = ((pci & 0x0F) << 8) | first[1]
            payload = list(first[2:])

            expected_seq = 1
            for header, data in frames[1:]:
                if header != first_header or not data:
                    continue
                cf_type = (data[0] >> 4) & 0x0F
                seq = data[0] & 0x0F
                if cf_type != 0x2:
                    continue
                if seq != (expected_seq & 0x0F):
                    # Keep the data but expose the mismatch in a conservative way.
                    expected_seq = seq
                payload.extend(data[1:])
                expected_seq += 1
                if len(payload) >= total_len:
                    return payload[:total_len]

            return payload[:total_len]

        # Some adapter modes (notably with CAN auto-formatting enabled) can return
        # already de-framed payload bytes without the ISO-TP PCI prefix. In that
        # case the first byte is the service identifier itself (for example 0x50,
        # 0x62, or 0x7F) rather than a single/first-frame PCI byte.
        if first[0] >= 0x40:
            return first

        # In practice service responses we care about should be SF or FF/CF.
        # Return the raw data bytes if the adapter gave us something unusual.
        return first[1:]

    # ---------------------------------------------------------------------
    # Convenience helpers
    # ---------------------------------------------------------------------

    def available_pids(self) -> Dict[int, PidDefinition]:
        """Return the built-in RX-8 PID definition table."""
        return dict(self.RX8_PIDS)

    def available_can_ids(self) -> Dict[int, CanIdDefinition]:
        """Return the built-in RX-8 direct CAN ID definition table."""
        return dict(self.RX8_CAN_IDS)


__all__ = [
    "Rx8VLinkerFS",
    "Rx8CanError",
    "AdapterConnectionError",
    "AdapterCommandError",
    "NoDataError",
    "BufferFullError",
    "BusBusyError",
    "NegativeResponseError",
    "PidDefinition",
    "CanIdDefinition",
]
