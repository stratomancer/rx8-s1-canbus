from __future__ import annotations

import queue

from typer.testing import CliRunner

from rx8_s1_canbus.cli import app, format_sample, sample_matches_filters


runner = CliRunner()


class FakeAdapter:
    def __init__(self, *args, **kwargs) -> None:
        self.started_session = False
        self.selected_bus = "HS"

    def __enter__(self) -> "FakeAdapter":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop_live_data()

    def switch_bus(self, target: str) -> None:
        self.selected_bus = target

    def start_diagnostic_session(self) -> dict[str, object]:
        self.started_session = True
        return {"service": 0x50}

    def get_live_data(self, *args, **kwargs) -> "queue.Queue[dict[str, object]]":
        sample_queue: "queue.Queue[dict[str, object]]" = queue.Queue()
        sample_queue.put(
            {
                "timestamp": 1.0,
                "pid": 0x000C,
                "name": "Engine RPM",
                "decoded": 850.0,
                "units": "rpm",
                "raw": bytes.fromhex("0D48"),
                "rx_id": 0x7E8,
            }
        )
        sample_queue.put(
            {
                "timestamp": 2.0,
                "pid": 0x0005,
                "name": "Engine Coolant Temperature",
                "decoded": 82,
                "units": "°C",
                "raw": bytes.fromhex("7A"),
                "rx_id": 0x7E8,
            }
        )
        return sample_queue

    def get_passive_can_data(self, *args, **kwargs) -> "queue.Queue[dict[str, object]]":
        sample_queue: "queue.Queue[dict[str, object]]" = queue.Queue()
        sample_queue.put(
            {
                "timestamp": 1.0,
                "id": 0x201,
                "name": "PCM Vehicle Speed & Engine RPM",
                "raw": bytes.fromhex("1075FFFF271000FF"),
                "decoded": {
                    "id": 0x201,
                    "name": "PCM Vehicle Speed & Engine RPM",
                    "rpm_cluster": 1090.0,
                    "speed_kmh": 0.0,
                },
            }
        )
        return sample_queue

    def stop_live_data(self, timeout: float = 1.0) -> None:
        return None

    def stop_passive_can_data(self, timeout: float = 1.0) -> None:
        return None


def test_sample_filtering_and_formatting() -> None:
    sample = {"pid": 0x000C, "name": "Engine RPM", "decoded": 900.0, "raw": b"\x00", "rx_id": 0x7E8}

    assert sample_matches_filters(sample, include_filters=["RPM"], exclude_filters=None)
    assert not sample_matches_filters(sample, include_filters=["ECT"], exclude_filters=None)
    assert not sample_matches_filters(sample, include_filters=None, exclude_filters=["RPM"])
    assert "Engine RPM" in format_sample(sample, show_timestamp=False)


def test_monitor_cli_applies_include_exclude_filters(monkeypatch) -> None:
    import rx8_s1_canbus.cli as cli_module

    monkeypatch.setattr(cli_module, "Rx8VLinkerFS", FakeAdapter)

    result = runner.invoke(
        app,
        [
            "monitor",
            "RPM",
            "ECT",
            "--count",
            "1",
            "--include",
            "RPM",
            "--exclude",
            "ECT",
            "--no-timestamp",
        ],
    )

    assert result.exit_code == 0
    assert "Engine RPM" in result.stdout
    assert "Engine Coolant Temperature" not in result.stdout


def test_list_pids_cli_filters_output() -> None:
    result = runner.invoke(app, ["list-pids", "--include", "RPM", "--exclude", "COOLANT"])

    assert result.exit_code == 0
    assert "Engine RPM" in result.stdout
    assert "Engine Coolant Temperature" not in result.stdout


def test_sniff_cli_outputs_passive_can_frames(monkeypatch) -> None:
    import rx8_s1_canbus.cli as cli_module

    monkeypatch.setattr(cli_module, "Rx8VLinkerFS", FakeAdapter)

    result = runner.invoke(
        app,
        [
            "sniff",
            "0x201",
            "--count",
            "1",
            "--no-timestamp",
        ],
    )

    assert result.exit_code == 0
    assert "0x201 PCM Vehicle Speed & Engine RPM" in result.stdout
    assert "rpm_cluster=1090.0" in result.stdout
