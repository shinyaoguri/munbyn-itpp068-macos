"""高レベル API (:class:`itpp068.Printer`) のテスト。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

import itpp068
from conftest import make_pdf, make_pdf_with_image
from itpp068 import FakeTransport, Printer, TextStyle
from itpp068.documents import UnsupportedDocumentError
from itpp068.errors import FontNotFoundError, ImageError, TransportError
from itpp068.pdf import PdfError

pytest.importorskip("pypdfium2", reason="PDF の印字には pypdfium2 が必要")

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


class TestPdf:
    def test_emits_one_raster_block_per_page(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.pdf(make_pdf(3), page_gap_dots=0)
        # ページごとに少なくとも 1 つの GS v 0 が出る (高さがあれば分割される)。
        assert transport.data.count(RASTER_HEADER) >= 3

    def test_raster_width_matches_print_width(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.pdf(make_pdf(1))
        assert transport.data[4:6] == b"\x48\x00"  # 576 / 8 = 72

    def test_page_gap_is_inserted_between_pages_only(
        self, transport: FakeTransport
    ) -> None:
        printer = Printer(transport)
        printer.pdf(make_pdf(3), page_gap_dots=16)
        assert transport.data.count(b"\x1b\x4a\x10") == 2  # 3 ページなら間は 2 つ
        assert not transport.data.startswith(b"\x1b\x4a")  # 先頭に余白は入れない

    def test_no_gap_when_disabled(self, transport: FakeTransport) -> None:
        Printer(transport).pdf(make_pdf(2), page_gap_dots=0)
        assert b"\x1b\x4a" not in transport.data

    def test_page_selection_by_list(self, transport: FakeTransport) -> None:
        printer = Printer(transport)
        printer.pdf(make_pdf(4), pages=[2], page_gap_dots=0)
        one_page = len(transport.data)
        transport.clear()
        printer.pdf(make_pdf(4), pages=[2, 3], page_gap_dots=0)
        assert len(transport.data) > one_page

    def test_page_selection_by_spec_string(self, transport: FakeTransport) -> None:
        printer = Printer(transport)
        printer.pdf(make_pdf(4), pages="1-2", page_gap_dots=0)
        by_spec = len(transport.data)
        transport.clear()
        printer.pdf(make_pdf(4), pages=[1, 2], page_gap_dots=0)
        assert len(transport.data) == by_spec

    def test_invalid_page_spec_is_reported(self, printer: Printer) -> None:
        with pytest.raises(PdfError, match="存在しないページ"):
            printer.pdf(make_pdf(2), pages="5")

    def test_missing_pdf_is_reported(self, printer: Printer) -> None:
        with pytest.raises(PdfError, match="見つかりません"):
            printer.pdf("/nonexistent/report.pdf")


class TestPdfPhotoHandling:
    """PDF 内の写真がしきい値で潰れないこと。"""

    def test_region_aware_is_the_default(self, transport: FakeTransport) -> None:
        printer = Printer(transport)
        printer.pdf(make_pdf_with_image())
        region_aware = transport.data
        transport.clear()
        printer.pdf(make_pdf_with_image(), dither="none")
        assert region_aware != transport.data, "領域別が既定になっていません"

    def test_region_aware_prints_fewer_black_dots_than_thresholding(
        self, transport: FakeTransport
    ) -> None:
        # しきい値だけだと階調画像が真っ黒に潰れ、黒ドットが過剰になる。
        def black_dots(**kwargs: object) -> int:
            transport.clear()
            Printer(transport).pdf(make_pdf_with_image(), **kwargs)  # type: ignore[arg-type]
            return sum(bin(byte).count("1") for byte in transport.data)

        assert black_dots() < black_dots(dither="none")

    def test_explicit_dither_applies_to_the_whole_page(
        self, transport: FakeTransport
    ) -> None:
        printer = Printer(transport)
        printer.pdf(make_pdf_with_image(), dither="floyd-steinberg")
        whole_page = transport.data
        transport.clear()
        printer.pdf(make_pdf_with_image())
        assert whole_page != transport.data

    def test_photo_gamma_changes_the_output(self, transport: FakeTransport) -> None:
        printer = Printer(transport)
        printer.pdf(make_pdf_with_image(), photo_gamma=1.0)
        dark = transport.data
        transport.clear()
        printer.pdf(make_pdf_with_image(), photo_gamma=2.2)
        assert dark != transport.data

    def test_photo_dither_method_changes_the_output(
        self, transport: FakeTransport
    ) -> None:
        printer = Printer(transport)
        printer.pdf(make_pdf_with_image(), photo_dither="bayer")
        bayer = transport.data
        transport.clear()
        printer.pdf(make_pdf_with_image(), photo_dither="atkinson")
        assert bayer != transport.data

    def test_pages_without_images_are_unaffected(
        self, transport: FakeTransport
    ) -> None:
        # 写真がなければ領域別でも全体しきい値と同じ結果になる。
        printer = Printer(transport)
        printer.pdf(make_pdf(1))
        region_aware = transport.data
        transport.clear()
        printer.pdf(make_pdf(1), dither="none")
        assert region_aware == transport.data

    def test_raster_width_is_still_the_print_width(
        self, printer: Printer, transport: FakeTransport
    ) -> None:
        printer.pdf(make_pdf_with_image())
        assert transport.data[4:6] == b"\x48\x00"  # 576 / 8 = 72


class TestPhotoDefaults:
    """写真向けの既定値は実機で 6 通りを刷り比べて選んだもの。

    画面で良く見えても紙の上では暗く沈むため、値は実機での見え方に合わせてある。
    うっかり変えると印字結果が目に見えて変わるので、ここで固定する。
    """

    def test_pdf_photo_defaults(self) -> None:
        import inspect

        signature = inspect.signature(Printer.pdf)
        assert signature.parameters["photo_dither"].default == "atkinson"
        assert signature.parameters["photo_gamma"].default == pytest.approx(1.8)
        assert signature.parameters["photo_sharpen"].default == pytest.approx(0.8)

    def test_binarize_mixed_matches_the_printer_defaults(self) -> None:
        import inspect

        from itpp068 import raster

        mixed = inspect.signature(raster.binarize_mixed).parameters
        printer = inspect.signature(Printer.pdf).parameters
        for name in ("photo_dither", "photo_gamma", "photo_sharpen"):
            assert mixed[name].default == printer[name].default

    def test_image_files_use_the_photo_settings(
        self, transport: FakeTransport, tmp_path: Path
    ) -> None:
        # 画像ファイルを「とりあえず刷る」のも写真用途なので同じ設定を使う。
        source = Image.new("L", (256, 64))
        source.putdata([round(x * 255 / 255) for _ in range(64) for x in range(256)])
        path = tmp_path / "photo.png"
        source.save(path)

        printer = Printer(transport)
        printer.print_file(path)
        via_print_file = transport.data
        transport.clear()
        printer.image(path, dither="atkinson", gamma=1.8, sharpen=0.8)
        assert via_print_file == transport.data

    def test_plain_image_call_keeps_neutral_tone(self) -> None:
        import inspect

        # Printer.image は素の部品なので、勝手に階調をいじらない。
        signature = inspect.signature(Printer.image)
        assert signature.parameters["gamma"].default == pytest.approx(1.0)
        assert signature.parameters["sharpen"].default == pytest.approx(0.0)


class TestImageQualityOptions:
    def test_dither_method_can_be_named(self, transport: FakeTransport) -> None:
        printer = Printer(transport)
        source = Image.new("L", (64, 16))
        source.putdata([round(x * 255 / 63) for _ in range(16) for x in range(64)])
        printer.image(source, dither="bayer")
        bayer = transport.data
        transport.clear()
        printer.image(source, dither="atkinson")
        assert bayer != transport.data

    def test_bool_dither_still_works(self, transport: FakeTransport) -> None:
        # 以前の API を壊さないこと。
        printer = Printer(transport)
        source = Image.new("L", (64, 16), 128)
        printer.image(source, dither=True)
        as_bool = transport.data
        transport.clear()
        printer.image(source, dither="floyd-steinberg")
        assert as_bool == transport.data

    def test_gamma_lightens_the_output(self, transport: FakeTransport) -> None:
        def black_dots(**kwargs: object) -> int:
            transport.clear()
            source = Image.new("L", (64, 16))
            source.putdata([round(x * 255 / 63) for _ in range(16) for x in range(64)])
            Printer(transport).image(source, dither="atkinson", **kwargs)  # type: ignore[arg-type]
            return sum(bin(byte).count("1") for byte in transport.data)

        assert black_dots(gamma=2.0) < black_dots(gamma=1.0)

    def test_unknown_dither_method_is_reported(self, printer: Printer) -> None:
        with pytest.raises(ImageError, match="未対応の二値化方式"):
            printer.image(Image.new("L", (16, 16), 128), dither="halftone")  # type: ignore[arg-type]


class TestPrintFile:
    def test_prints_a_pdf(
        self, printer: Printer, transport: FakeTransport, pdf_path: Path
    ) -> None:
        printer.print_file(pdf_path)
        assert transport.data.startswith(RASTER_HEADER)

    def test_prints_an_image(
        self, printer: Printer, transport: FakeTransport, tmp_path: Path
    ) -> None:
        path = tmp_path / "logo.png"
        Image.new("L", (64, 32), 0).save(path)
        printer.print_file(path)
        assert transport.data.startswith(RASTER_HEADER)

    def test_prints_text(
        self, printer: Printer, transport: FakeTransport, tmp_path: Path
    ) -> None:
        path = tmp_path / "memo.txt"
        path.write_text("日本語のメモ", encoding="utf-8")
        printer.print_file(path)
        assert transport.data.startswith(RASTER_HEADER)

    def test_pdf_uses_a_higher_threshold_than_images(
        self, transport: FakeTransport, pdf_path: Path
    ) -> None:
        # PDF の既定 (190) と画像の既定 (128) では二値化の結果が変わる。
        printer = Printer(transport)
        printer.print_file(pdf_path)
        with_pdf_default = transport.data
        transport.clear()
        printer.pdf(pdf_path, threshold=128)
        assert transport.data != with_pdf_default

    def test_pages_is_rejected_for_non_pdf(
        self, printer: Printer, tmp_path: Path
    ) -> None:
        path = tmp_path / "memo.txt"
        path.write_text("メモ", encoding="utf-8")
        with pytest.raises(ValueError, match="pages は PDF"):
            printer.print_file(path, pages="1")

    def test_rotation_is_rejected_for_non_pdf(
        self, printer: Printer, tmp_path: Path
    ) -> None:
        path = tmp_path / "logo.png"
        Image.new("L", (16, 16), 0).save(path)
        with pytest.raises(ValueError, match="rotation は PDF"):
            printer.print_file(path, rotation=90)

    def test_unknown_file_type_is_reported(
        self, printer: Printer, tmp_path: Path
    ) -> None:
        path = tmp_path / "blob.dat"
        path.write_bytes(b"\x00\x01\x02" * 40)
        with pytest.raises(UnsupportedDocumentError, match="判別できない"):
            printer.print_file(path)

    def test_missing_file_is_reported(self, printer: Printer) -> None:
        with pytest.raises(UnsupportedDocumentError, match="見つかりません"):
            printer.print_file("/nonexistent/report.pdf")


class TestOneLiners:
    def test_print_file_feeds_and_cuts(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        path = tmp_path / "memo.txt"
        path.write_text("メモ", encoding="utf-8")
        fake = FakeTransport()
        monkeypatch.setattr(
            Printer, "open", classmethod(lambda cls, **kwargs: cls(fake))
        )
        itpp068.print_file(path)
        assert fake.data.endswith(b"\x1b\x64\x03" + b"\x1d\x56\x42\x28")
        assert fake.closed

    def test_print_file_can_skip_the_cut(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        path = tmp_path / "memo.txt"
        path.write_text("メモ", encoding="utf-8")
        fake = FakeTransport()
        monkeypatch.setattr(
            Printer, "open", classmethod(lambda cls, **kwargs: cls(fake))
        )
        itpp068.print_file(path, cut=False, feed=0)
        assert b"\x1d\x56" not in fake.data

    def test_print_text_prints_and_cuts(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake = FakeTransport()
        monkeypatch.setattr(
            Printer, "open", classmethod(lambda cls, **kwargs: cls(fake))
        )
        itpp068.print_text("こんにちは", scale=2)
        assert fake.data.startswith(RASTER_HEADER)
        assert fake.data.endswith(b"\x1d\x56\x42\x28")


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
