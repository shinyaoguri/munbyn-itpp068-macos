"""ESC/POS コマンドのバイト列を、既知の期待値と厳密に比較する。"""

from __future__ import annotations

import pytest

from itpp068 import commands


class TestBasicCommands:
    def test_initialize(self) -> None:
        assert commands.initialize() == b"\x1b\x40"

    @pytest.mark.parametrize(
        ("align", "expected"),
        [("left", b"\x1b\x61\x00"), ("center", b"\x1b\x61\x01"), ("right", b"\x1b\x61\x02")],
    )
    def test_justification(self, align: str, expected: bytes) -> None:
        assert commands.justification(align) == expected  # type: ignore[arg-type]

    def test_justification_rejects_unknown_align(self) -> None:
        with pytest.raises(ValueError, match="align"):
            commands.justification("middle")  # type: ignore[arg-type]

    def test_bold(self) -> None:
        assert commands.bold(True) == b"\x1b\x45\x01"
        assert commands.bold(False) == b"\x1b\x45\x00"

    def test_underline(self) -> None:
        assert commands.underline(2) == b"\x1b\x2d\x02"

    def test_underline_rejects_out_of_range(self) -> None:
        with pytest.raises(ValueError, match="underline"):
            commands.underline(3)  # type: ignore[arg-type]

    def test_reverse(self) -> None:
        assert commands.reverse(True) == b"\x1d\x42\x01"


class TestCharSize:
    def test_normal_size_is_zero(self) -> None:
        assert commands.char_size(1, 1) == b"\x1d\x21\x00"

    def test_double_width_and_height(self) -> None:
        # 横倍率は上位ニブル、縦倍率は下位ニブルに (値 - 1) が入る。
        assert commands.char_size(2, 2) == b"\x1d\x21\x11"

    def test_maximum_size(self) -> None:
        assert commands.char_size(8, 8) == b"\x1d\x21\x77"

    @pytest.mark.parametrize(("width", "height"), [(0, 1), (1, 0), (9, 1), (1, 9)])
    def test_rejects_out_of_range(self, width: int, height: int) -> None:
        with pytest.raises(ValueError, match=r"1\.\.8"):
            commands.char_size(width, height)


class TestFeedAndCut:
    def test_feed_lines(self) -> None:
        assert commands.feed_lines(3) == b"\x1b\x64\x03"

    def test_feed_lines_boundary(self) -> None:
        assert commands.feed_lines(0) == b"\x1b\x64\x00"
        assert commands.feed_lines(255) == b"\x1b\x64\xff"

    def test_feed_lines_rejects_overflow(self) -> None:
        with pytest.raises(ValueError, match=r"0\.\.255"):
            commands.feed_lines(256)

    def test_feed_dots(self) -> None:
        assert commands.feed_dots(24) == b"\x1b\x4a\x18"

    def test_partial_cut_is_default(self) -> None:
        assert commands.cut() == b"\x1d\x56\x42\x00"

    def test_full_cut_with_feed(self) -> None:
        assert commands.cut("full", 40) == b"\x1d\x56\x41\x28"

    def test_cut_rejects_unknown_mode(self) -> None:
        with pytest.raises(ValueError, match="mode"):
            commands.cut("shred")  # type: ignore[arg-type]


class TestCashDrawer:
    def test_pin_2_pulse(self) -> None:
        # 100ms は 2ms 単位に丸められて 50 (0x32) になる。
        assert commands.cash_drawer(2, 100, 100) == b"\x1b\x70\x00\x32\x32"

    def test_pin_5_pulse(self) -> None:
        assert commands.cash_drawer(5, 100, 100) == b"\x1b\x70\x01\x32\x32"

    def test_long_pulse_is_clamped_to_255(self) -> None:
        assert commands.cash_drawer(2, 10_000, 10_000) == b"\x1b\x70\x00\xff\xff"

    def test_rejects_unknown_pin(self) -> None:
        with pytest.raises(ValueError, match="pin"):
            commands.cash_drawer(3)  # type: ignore[arg-type]


class TestSixteenBitParameters:
    def test_print_area_width_is_little_endian(self) -> None:
        assert commands.print_area_width(576) == b"\x1d\x57\x40\x02"

    def test_left_margin_is_little_endian(self) -> None:
        assert commands.left_margin(0) == b"\x1d\x4c\x00\x00"

    def test_rejects_values_above_16_bits(self) -> None:
        with pytest.raises(ValueError, match=r"0\.\.65535"):
            commands.print_area_width(65536)


class TestStatusAndRaster:
    @pytest.mark.parametrize("kind", [1, 2, 3, 4])
    def test_real_time_status(self, kind: int) -> None:
        assert commands.real_time_status(kind) == bytes([0x10, 0x04, kind])

    @pytest.mark.parametrize("kind", [0, 5])
    def test_real_time_status_rejects_out_of_range(self, kind: int) -> None:
        with pytest.raises(ValueError, match=r"1\.\.4"):
            commands.real_time_status(kind)

    def test_raster_header_for_full_width(self) -> None:
        # 576 ドット = 72 バイト/行、高さ 61 行。
        assert commands.raster_header(72, 61) == b"\x1d\x76\x30\x00\x48\x00\x3d\x00"

    def test_raster_header_encodes_tall_images(self) -> None:
        assert commands.raster_header(72, 300) == b"\x1d\x76\x30\x00\x48\x00\x2c\x01"

    def test_raster_header_rejects_unknown_mode(self) -> None:
        with pytest.raises(ValueError, match="mode"):
            commands.raster_header(72, 10, mode=4)


class TestLineSpacing:
    def test_default_line_spacing(self) -> None:
        assert commands.line_spacing() == b"\x1b\x32"

    def test_explicit_line_spacing(self) -> None:
        assert commands.line_spacing(30) == b"\x1b\x33\x1e"


def test_text_line_appends_newline() -> None:
    assert commands.text_line("OK") == b"OK\n"


def test_text_line_replaces_unencodable_characters() -> None:
    # 日本語はテキストモードでは化けるため、ここでは置換されることだけを保証する。
    assert commands.text_line("あ") == b"?\n"
