"""実機の ITPP068 が USB 接続されている場合のみ実行するテスト。

既定ではスキップされる (``pyproject.toml`` の ``-m 'not hardware'``)。実行するには::

    pytest -m hardware

``test_prints_a_short_line`` だけが感熱紙を消費する。他はすべて非破壊。
"""

from __future__ import annotations

import pytest

from itpp068 import Printer, UsbTransport, find_devices
from itpp068.raster import PRINT_WIDTH_DOTS

pytestmark = pytest.mark.hardware


@pytest.fixture(scope="module")
def device_info():  # type: ignore[no-untyped-def]
    devices = find_devices()
    if not devices:
        pytest.skip("USB プリンタが接続されていません")
    return devices[0]


@pytest.fixture
def printer(device_info):  # type: ignore[no-untyped-def]
    with Printer(UsbTransport(device_info)) as opened:
        yield opened


class TestDiscovery:
    def test_printer_is_detected(self, device_info) -> None:  # type: ignore[no-untyped-def]
        assert device_info.endpoint_out is not None

    def test_printer_reports_escpos_support_via_cups(self) -> None:
        from itpp068 import cups_devices

        entries = cups_devices()
        if not entries:
            pytest.skip("CUPS が USB デバイスを報告していません")
        assert any(
            entry.device_id and "ESC/POS" in entry.device_id for entry in entries
        ), f"ESC/POS を名乗るデバイスがありません: {[e.device_id for e in entries]}"

    def test_connection_is_bidirectional(self, device_info) -> None:  # type: ignore[no-untyped-def]
        # ステータス取得には bulk IN エンドポイントが必要。
        assert device_info.bidirectional


class TestStatus:
    def test_status_is_readable(self, printer: Printer) -> None:
        state = printer.status()
        assert set(state.raw) == {1, 2, 3, 4}

    def test_printer_is_ready(self, printer: Printer) -> None:
        state = printer.status()
        assert state.ready, f"印字できる状態ではありません: {state.describe()}"

    def test_status_is_stable_across_repeated_queries(self, printer: Printer) -> None:
        assert printer.status().raw == printer.status().raw


class TestPrinting:
    def test_prints_a_short_line(self, printer: Printer) -> None:
        """日本語・QR・カットを 1 枚で確認する (感熱紙を数センチ消費する)。"""
        printer.text("実機テスト OK 日本語", align="center")
        printer.qr("https://example.com", size=5)
        printer.feed(2)
        printer.cut()
        printer.flush()
        # 送信直後もオンラインのままであること (バッファ溢れやエラー停止がない)。
        assert printer.status().online

    def test_full_width_bar_does_not_stall_the_printer(self, printer: Printer) -> None:
        """印字幅いっぱいのラスタを送っても停止しないこと。"""
        from itpp068.raster import solid_bar

        printer.image(solid_bar(PRINT_WIDTH_DOTS, 8), dither=False)
        printer.feed(2)
        printer.cut()
        printer.flush()
        assert printer.status().ready
