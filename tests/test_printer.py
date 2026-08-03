"""高レベル API (:class:`itpp068.Printer`) のテスト。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from itpp068 import FakeTransport, Printer, TextStyle
from itpp068.errors import FontNotFoundError, ImageError, TransportError

RASTER_HEADER = b"\x1d\x76\x30\x00"


class TestConstruction:
    def test_constructor_sends_nothing(self, transport: FakeTransport) -> None:
        # コンストラクタが通信すると、テストや preview で副作用が出る。
        Printer(transport)
        assert transport.data == b""

    def test_rejects_non_positive_width(self, transport: FakeTransport) -> None:
        with pytest.raises(ValueError, match="width_dots"):
            Printer(transport, width_dots=0)

    def test_reset_emits_initialize(self, printer: Printer, transport: FakeTransport) -> None:
        printer.reset()
        assert transport.data == b"\x1b\x40"

    def test_methods_are_chainable(self, printer: Printer) -> None:
        assert printer.feed(1).cut() is printer


class TestText:
    def test_emits_a_raster_command(self, printer: Printer, transport: FakeTransport) -> None:
        printer.text("あ")
        assert transport.data.startswith(RASTER_HEADER)

    def test_raster_width_matches_print_width(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.text("あ")
        # ヘッダの xL/xH は 1 行あたりのバイト数 = 576 / 8 = 72。
        assert transport.data[4:6] == b"\x48\x00"

    def test_narrow_paper_produces_narrower_raster(self, transport: FakeTransport) -> None:
        Printer(transport, width_dots=384).text("あ")
        assert transport.data[4:6] == b"\x30\x00"  # 384 / 8 = 48

    def test_scale_increases_output_size(self, transport: FakeTransport) -> None:
        printer = Printer(transport)
        printer.text("あ")
        small = len(transport.data)
        transport.clear()
        printer.text("あ", scale=3)
        assert len(transport.data) > small

    def test_style_object_overrides_keyword_arguments(
        self, transport: FakeTransport
    ) -> None:
        printer = Printer(transport)
        printer.text("あ", style=TextStyle(scale=4))
        with_style = len(transport.data)
        transport.clear()
        printer.text("あ", scale=4)
        assert len(transport.data) == with_style

    def test_rendered_text_is_thresholded_not_dithered(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        # 組版済みの文字に誤差拡散をかけると、輪郭が点々に崩れて読みにくくなる。
        from itpp068 import raster
        from itpp068.text import render_text

        printer.text("あいうえお漢字")
        rendered = render_text("あいうえお漢字", width=printer.width_dots)

        def encode(*, dither: bool) -> bytes:
            bitmap = raster.prepare_image(
                rendered, dither=dither, canvas_width=printer.width_dots, align="left"
            )
            return b"".join(raster.raster_commands(bitmap))

        assert transport.data == encode(dither=False)
        # 二つの方式が実際に異なる出力になることも確かめておく。
        assert encode(dither=False) != encode(dither=True)

    def test_font_can_be_specified_per_call(self, transport: FakeTransport) -> None:
        from itpp068 import fonts

        mincho = Path("/System/Library/Fonts/ヒラギノ明朝 ProN.ttc")
        if not mincho.is_file():
            pytest.skip("ヒラギノ明朝が見つかりません")
        printer = Printer(transport)
        printer.text("明朝体のテスト", font=str(mincho))
        with_mincho = transport.data
        transport.clear()
        printer.text("明朝体のテスト")
        assert with_mincho != transport.data
        assert fonts.font_spec(str(mincho)).path == mincho

    def test_unknown_font_path_is_reported(self, printer: Printer) -> None:
        with pytest.raises(FontNotFoundError, match="ありません"):
            printer.text("あ", font="/nonexistent/font.ttf")

    def test_default_font_size_is_used(self, transport: FakeTransport) -> None:
        Printer(transport, default_font_size=48).text("あ")
        large = len(transport.data)
        transport.clear()
        Printer(transport, default_font_size=24).text("あ")
        assert len(transport.data) < large


class TestImage:
    def test_emits_raster_command(self, printer: Printer, transport: FakeTransport) -> None:
        printer.image(Image.new("L", (16, 4), 0), dither=False)
        assert transport.data.startswith(RASTER_HEADER)

    def test_image_is_padded_to_full_print_width(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        # 揃え位置をプリンタ設定に頼らないため、常に印字幅いっぱいのキャンバスに置く。
        printer.image(Image.new("L", (16, 4), 0), dither=False)
        assert transport.data[4:6] == b"\x48\x00"

    def test_alignment_changes_black_pixel_position(
        self, transport: FakeTransport
    ) -> None:
        printer = Printer(transport)
        source = Image.new("L", (16, 1), 0)

        def first_row(align: str) -> bytes:
            transport.clear()
            printer.image(source, dither=False, align=align)  # type: ignore[arg-type]
            return transport.data[8:80]

        assert first_row("left")[0] == 0xFF
        assert first_row("right")[-1] == 0xFF
        assert first_row("center")[0] == 0x00

    def test_rejects_missing_file(self, printer: Printer) -> None:
        with pytest.raises(ImageError, match="見つかりません"):
            printer.image("/nonexistent/logo.png")


class TestRule:
    def test_emits_raster_command(self, printer: Printer, transport: FakeTransport) -> None:
        printer.rule()
        assert transport.data.startswith(RASTER_HEADER)

    def test_thickness_controls_row_count(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.rule(thickness=5)
        assert transport.data[6:8] == b"\x05\x00"

    def test_rejects_margin_wider_than_paper(self, printer: Printer) -> None:
        with pytest.raises(ValueError, match="margin"):
            printer.rule(margin=400)


class TestCodes:
    def test_qr_is_wrapped_in_justification(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.qr("A", align="center")
        assert transport.data.startswith(b"\x1b\x61\x01")
        assert transport.data.endswith(b"\x1b\x61\x00")

    def test_left_aligned_code_emits_no_justification(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.qr("A", align="left")
        assert b"\x1b\x61" not in transport.data

    def test_barcode_auto_completes_check_digit(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.barcode("491234567890", kind="jan13", align="left")
        assert b"4912345678904" in transport.data

    def test_pdf417_emits_print_command(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.pdf417("HELLO", align="left")
        assert transport.data.endswith(b"\x1d\x28\x6b\x03\x00\x30\x51\x30")


class TestPaperControl:
    def test_feed_lines(self, printer: Printer, transport: FakeTransport) -> None:
        printer.feed(3)
        assert transport.data == b"\x1b\x64\x03"

    def test_feed_dots(self, printer: Printer, transport: FakeTransport) -> None:
        printer.feed_dots(24)
        assert transport.data == b"\x1b\x4a\x18"

    def test_cut_feeds_before_cutting(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        # 印字部分をカッター位置まで送らないと、直前の内容が切り落とされる。
        printer.cut()
        assert transport.data == b"\x1d\x56\x42\x28"

    def test_cash_drawer(self, printer: Printer, transport: FakeTransport) -> None:
        printer.cash_drawer(5)
        assert transport.data == b"\x1b\x70\x01\x32\x32"


class TestLifecycle:
    def test_context_manager_flushes_and_closes(self, transport: FakeTransport) -> None:
        with Printer(transport) as printer:
            printer.feed(1)
        assert transport.flush_count == 1
        assert transport.closed

    def test_context_manager_does_not_cut_automatically(
        self, transport: FakeTransport
    ) -> None:
        # 意図しない紙の消費を避けるため、終了時に紙送り・カットはしない。
        with Printer(transport) as printer:
            printer.text("あ")
        assert b"\x1d\x56" not in transport.data
        assert not transport.data.endswith(b"\x1b\x64\x01")

    def test_failure_inside_context_skips_flush(self, transport: FakeTransport) -> None:
        with pytest.raises(RuntimeError), Printer(transport) as printer:
            printer.text("あ")
            raise RuntimeError("boom")
        assert transport.flush_count == 0
        assert transport.closed

    def test_raw_after_close_raises(self, transport: FakeTransport) -> None:
        printer = Printer(transport)
        printer.close()
        with pytest.raises(TransportError, match="閉じた"):
            printer.raw(b"x")


class TestStatus:
    def test_reads_and_decodes_status(self, transport: FakeTransport) -> None:
        transport.responses.extend([b"\x16", b"\x12", b"\x12", b"\x12"])
        state = Printer(transport).status()
        assert state.ready
        assert state.raw == {1: 0x16, 2: 0x12, 3: 0x12, 4: 0x12}
