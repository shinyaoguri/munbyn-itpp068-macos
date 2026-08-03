"""トランスポート層のテスト。

実機や CUPS を必要とする経路は、``subprocess.run`` を差し替えて検証する。
"""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from itpp068 import device
from itpp068 import transport as transport_module
from itpp068.errors import DeviceNotFoundError, NotBidirectionalError, TransportError
from itpp068.transport import CupsRawTransport, FakeTransport, open_transport


class TestFakeTransport:
    def test_records_written_bytes_in_order(self) -> None:
        fake = FakeTransport()
        fake.write(b"ab")
        fake.write(b"cd")
        assert fake.data == b"abcd"

    def test_clear_discards_recorded_bytes(self) -> None:
        fake = FakeTransport()
        fake.write(b"ab")
        fake.clear()
        assert fake.data == b""

    def test_read_returns_queued_responses_in_order(self) -> None:
        fake = FakeTransport(responses=[b"\x01", b"\x02"])
        assert fake.read(1) == b"\x01"
        assert fake.read(1) == b"\x02"

    def test_read_truncates_to_requested_size(self) -> None:
        assert FakeTransport(responses=[b"abcd"]).read(2) == b"ab"

    def test_read_without_queued_response_raises(self) -> None:
        with pytest.raises(TransportError, match="応答が積まれていません"):
            FakeTransport().read(1)

    def test_write_after_close_raises(self) -> None:
        fake = FakeTransport()
        fake.close()
        with pytest.raises(TransportError, match="閉じた"):
            fake.write(b"x")

    def test_context_manager_flushes_and_closes(self) -> None:
        with FakeTransport() as fake:
            fake.write(b"x")  # type: ignore[attr-defined]
        assert fake.flush_count == 1  # type: ignore[attr-defined]
        assert fake.closed  # type: ignore[attr-defined]

    def test_context_manager_skips_flush_when_body_raised(self) -> None:
        # 途中で失敗したジョブを中途半端に印字してしまわないこと。
        fake = FakeTransport()
        with pytest.raises(RuntimeError), fake:
            fake.write(b"x")
            raise RuntimeError("boom")
        assert fake.flush_count == 0
        assert fake.closed


class TestCupsRawTransport:
    def test_is_one_way(self) -> None:
        assert CupsRawTransport("q").bidirectional is False

    def test_read_raises_not_bidirectional(self) -> None:
        with pytest.raises(NotBidirectionalError, match="ステータス取得"):
            CupsRawTransport("q").read(1)

    def test_buffers_until_flush(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[dict[str, Any]] = []

        def fake_run(cmd: list[str], **kwargs: Any) -> Any:
            calls.append({"cmd": cmd, "input": kwargs.get("input")})
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        monkeypatch.setattr(transport_module.subprocess, "run", fake_run)
        cups = CupsRawTransport("receipt")
        cups.write(b"ab")
        cups.write(b"cd")
        assert calls == []  # ここまでは何も送っていない
        cups.flush()
        assert len(calls) == 1
        assert calls[0]["input"] == b"abcd"
        assert "-o" in calls[0]["cmd"] and "raw" in calls[0]["cmd"]
        assert "receipt" in calls[0]["cmd"]

    def test_flush_without_data_does_not_spawn_lp(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("空のジョブで lp を起動してはいけない")

        monkeypatch.setattr(transport_module.subprocess, "run", fail)
        CupsRawTransport("receipt").flush()

    def test_reports_lp_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_run(cmd: list[str], **kwargs: Any) -> Any:
            return subprocess.CompletedProcess(cmd, 1, b"", b"lp: queue not found")

        monkeypatch.setattr(transport_module.subprocess, "run", fake_run)
        cups = CupsRawTransport("missing")
        cups.write(b"x")
        with pytest.raises(TransportError, match="queue not found"):
            cups.flush()

    def test_close_flushes_pending_data(self, monkeypatch: pytest.MonkeyPatch) -> None:
        sent: list[bytes] = []

        def fake_run(cmd: list[str], **kwargs: Any) -> Any:
            sent.append(kwargs["input"])
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        monkeypatch.setattr(transport_module.subprocess, "run", fake_run)
        cups = CupsRawTransport("receipt")
        cups.write(b"payload")
        cups.close()
        assert sent == [b"payload"]


class TestQueueSelection:
    @pytest.mark.parametrize(
        "uri",
        [
            "usb://Printer/POS-80?serial=544336595922556306",
            "usb://Printer/POS-58",
        ],
    )
    def test_receipt_printer_uris_are_recognized(self, uri: str) -> None:
        assert device.CupsQueue("q", uri).looks_like_receipt_printer

    @pytest.mark.parametrize(
        "uri",
        [
            "dnssd://Brother%20HL-L3230CDW%20series._ipp._tcp.local./",
            "ipp://192.168.1.10/ipp/print",
            "usb://Brother/HL-L3230CDW",
        ],
    )
    def test_other_printers_are_not_recognized(self, uri: str) -> None:
        # ESC/POS のバイト列を無関係なプリンタへ流すと大量の紙を無駄にする。
        assert not device.CupsQueue("q", uri).looks_like_receipt_printer


class TestCupsQueueParsing:
    """``lpstat`` の出力はロケールで文言が変わるため、両方の書式を確かめる。"""

    NAMES = "ITPP068\nBrother_HL_L3230CDW_series\n"

    @pytest.mark.parametrize(
        "lpstat_v",
        [
            # 英語ロケール
            "device for ITPP068: usb://Printer/POS-80?serial=5443\n"
            "device for Brother_HL_L3230CDW_series: dnssd://Brother._ipp._tcp.local./\n",
            # 日本語ロケール (macOS は LC_ALL を設定しても英語に戻らない)
            "ITPP068のデバイス: usb://Printer/POS-80?serial=5443\n"
            "Brother_HL_L3230CDW_seriesのデバイス: dnssd://Brother._ipp._tcp.local./\n",
        ],
        ids=["english", "japanese"],
    )
    def test_parses_both_locales(
        self, monkeypatch: pytest.MonkeyPatch, lpstat_v: str
    ) -> None:
        monkeypatch.setattr(
            device, "_run_lpstat", lambda *args: self.NAMES if args == ("-e",) else lpstat_v
        )
        queues = device.cups_queues()
        assert [q.name for q in queues] == ["ITPP068", "Brother_HL_L3230CDW_series"]
        assert queues[0].uri == "usb://Printer/POS-80?serial=5443"

    def test_only_the_receipt_printer_is_selected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            device,
            "_run_lpstat",
            lambda *args: self.NAMES
            if args == ("-e",)
            else "ITPP068のデバイス: usb://Printer/POS-80?serial=5443\n"
            "Brother_HL_L3230CDW_seriesのデバイス: dnssd://Brother._ipp._tcp.local./\n",
        )
        assert [q.name for q in device.receipt_printer_queues()] == ["ITPP068"]

    def test_returns_empty_when_lpstat_is_unavailable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(device, "_run_lpstat", lambda *args: None)
        assert device.cups_queues() == []

    def test_ignores_lines_without_a_known_queue_name(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            device,
            "_run_lpstat",
            lambda *args: "ITPP068\n" if args == ("-e",) else "scheduler is running\n",
        )
        assert device.cups_queues() == []


class TestOpenTransport:
    def test_explicit_queue_skips_usb(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("cups_queue 指定時に USB を探してはいけない")

        monkeypatch.setattr(transport_module, "find_device", fail)
        opened = open_transport(cups_queue="receipt")
        assert isinstance(opened, CupsRawTransport)
        assert opened.queue == "receipt"

    def test_falls_back_to_receipt_queue_when_usb_fails(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def no_device(**kwargs: Any) -> Any:
            raise DeviceNotFoundError("見つかりません")

        monkeypatch.setattr(transport_module, "find_device", no_device)
        monkeypatch.setattr(
            transport_module,
            "receipt_printer_queues",
            lambda: [device.CupsQueue("POS80", "usb://Printer/POS-80")],
        )
        opened = open_transport()
        assert isinstance(opened, CupsRawTransport)
        assert opened.queue == "POS80"

    def test_raises_when_nothing_is_available(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def no_device(**kwargs: Any) -> Any:
            raise DeviceNotFoundError("見つかりません")

        monkeypatch.setattr(transport_module, "find_device", no_device)
        monkeypatch.setattr(transport_module, "receipt_printer_queues", list)
        with pytest.raises(DeviceNotFoundError, match="接続できません"):
            open_transport()


class TestDeviceInfo:
    def test_known_ids_are_recognized(self) -> None:
        info = device.DeviceInfo(
            vendor_id=device.VENDOR_ID,
            product_id=device.PRODUCT_ID,
            bus=0,
            address=7,
            interface=0,
            endpoint_out=0x02,
            endpoint_in=0x81,
            serial="544336595922556306",
            manufacturer="EPSON",
            product="TM-m30-ii",
        )
        assert info.is_known_itpp068
        assert info.bidirectional
        assert "04b8:0e20" in info.describe()
        assert "544336595922556306" in info.describe()

    def test_device_without_in_endpoint_is_one_way(self) -> None:
        info = device.DeviceInfo(
            vendor_id=0x1234,
            product_id=0x5678,
            bus=None,
            address=None,
            interface=0,
            endpoint_out=0x01,
            endpoint_in=None,
        )
        assert not info.is_known_itpp068
        assert not info.bidirectional
        assert "片方向" in info.describe()
