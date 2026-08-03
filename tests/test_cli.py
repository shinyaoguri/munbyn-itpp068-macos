"""CLI のテスト。

``Printer.open`` を差し替えて、実機を使わずに送信バイト列と終了コードを検証する。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from itpp068 import FakeTransport, Printer, cli


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> FakeTransport:
    """CLI が開くプリンタを、記録用トランスポートに差し替える。"""
    fake = FakeTransport(responses=[b"\x16", b"\x12", b"\x12", b"\x12"])
    opened: dict[str, Any] = {}

    def fake_open(**kwargs: Any) -> Printer:
        opened.update(kwargs)
        return Printer(fake, width_dots=kwargs.get("width_dots", 576))

    monkeypatch.setattr(cli.Printer, "open", staticmethod(fake_open))
    fake.opened = opened  # type: ignore[attr-defined]
    return fake


class TestArgumentParsing:
    def test_missing_command_is_an_error(self) -> None:
        with pytest.raises(SystemExit):
            cli.main([])

    def test_version_exits_cleanly(self) -> None:
        with pytest.raises(SystemExit) as exc:
            cli.main(["--version"])
        assert exc.value.code == 0

    def test_unknown_barcode_type_is_rejected_by_the_parser(self) -> None:
        with pytest.raises(SystemExit):
            cli.main(["barcode", "123", "--type", "qr"])


class TestTextCommand:
    def test_prints_a_raster_command(self, captured: FakeTransport) -> None:
        assert cli.main(["text", "こんにちは"]) == 0
        assert captured.data.startswith(b"\x1d\x76\x30\x00")

    def test_reads_from_stdin(
        self, captured: FakeTransport, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import io

        monkeypatch.setattr("sys.stdin", io.StringIO("標準入力から"))
        assert cli.main(["text", "-"]) == 0
        assert captured.data

    def test_cut_flag_appends_cut_command(self, captured: FakeTransport) -> None:
        assert cli.main(["text", "あ", "--cut"]) == 0
        assert captured.data.endswith(b"\x1d\x56\x42\x28")

    def test_feed_flag_appends_feed_command(self, captured: FakeTransport) -> None:
        assert cli.main(["text", "あ", "--feed", "3"]) == 0
        assert captured.data.endswith(b"\x1b\x64\x03")

    def test_without_flags_nothing_is_fed_or_cut(self, captured: FakeTransport) -> None:
        assert cli.main(["text", "あ"]) == 0
        assert b"\x1d\x56" not in captured.data

    def test_font_option_changes_the_output(self, monkeypatch: pytest.MonkeyPatch) -> None:
        mincho = "/System/Library/Fonts/ヒラギノ明朝 ProN.ttc"
        if not Path(mincho).is_file():
            pytest.skip("ヒラギノ明朝が見つかりません")

        def run(*extra: str) -> bytes:
            # cli.main はジョブごとにトランスポートを閉じるため、毎回作り直す。
            fake = FakeTransport()
            monkeypatch.setattr(
                cli.Printer, "open", staticmethod(lambda **kwargs: Printer(fake))
            )
            assert cli.main(["text", "明朝で印字", *extra]) == 0
            return fake.data

        assert run("--font", mincho) != run()

    def test_missing_font_reports_an_error(
        self, captured: FakeTransport, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["text", "あ", "--font", "/nonexistent/font.ttf"]) == 1
        assert "エラー" in capsys.readouterr().err

    def test_width_option_changes_raster_width(self, captured: FakeTransport) -> None:
        assert cli.main(["--width", "384", "text", "あ"]) == 0
        assert captured.data[4:6] == b"\x30\x00"  # 384 / 8 = 48


class TestCodeCommands:
    def test_qr_emits_print_symbol_command(self, captured: FakeTransport) -> None:
        assert cli.main(["qr", "https://example.com"]) == 0
        assert b"\x1d\x28\x6b\x03\x00\x31\x51\x30" in captured.data

    def test_barcode_completes_check_digit(self, captured: FakeTransport) -> None:
        assert cli.main(["barcode", "491234567890", "--type", "jan13"]) == 0
        assert b"4912345678904" in captured.data

    def test_invalid_barcode_data_reports_an_error(
        self, captured: FakeTransport, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["barcode", "123", "--type", "jan13"]) == 1
        assert "エラー" in capsys.readouterr().err


class TestImageCommand:
    def test_prints_an_image_file(self, captured: FakeTransport, tmp_path: Path) -> None:
        from PIL import Image

        path = tmp_path / "logo.png"
        Image.new("L", (32, 8), 0).save(path)
        assert cli.main(["image", str(path)]) == 0
        assert captured.data.startswith(b"\x1d\x76\x30\x00")

    def test_missing_file_reports_an_error(
        self, captured: FakeTransport, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["image", "/nonexistent/logo.png"]) == 1
        assert "見つかりません" in capsys.readouterr().err


class TestPrintCommand:
    def test_prints_a_pdf(self, captured: FakeTransport, pdf_path: Path) -> None:
        assert cli.main(["print", str(pdf_path)]) == 0
        assert captured.data.startswith(b"\x1d\x76\x30\x00")

    def test_prints_an_image(self, captured: FakeTransport, tmp_path: Path) -> None:
        from PIL import Image

        path = tmp_path / "logo.png"
        Image.new("L", (64, 32), 0).save(path)
        assert cli.main(["print", str(path)]) == 0
        assert captured.data.startswith(b"\x1d\x76\x30\x00")

    def test_prints_text(self, captured: FakeTransport, tmp_path: Path) -> None:
        path = tmp_path / "memo.txt"
        path.write_text("日本語のメモ", encoding="utf-8")
        assert cli.main(["print", str(path)]) == 0
        assert captured.data.startswith(b"\x1d\x76\x30\x00")

    def test_cuts_by_default(self, captured: FakeTransport, pdf_path: Path) -> None:
        # 「とりあえず刷る」コマンドなので、既定でカットまで済ませる。
        assert cli.main(["print", str(pdf_path)]) == 0
        assert captured.data.endswith(b"\x1d\x56\x42\x28")

    def test_no_cut_suppresses_the_cut(
        self, captured: FakeTransport, pdf_path: Path
    ) -> None:
        assert cli.main(["print", str(pdf_path), "--no-cut", "--feed", "0"]) == 0
        assert b"\x1d\x56" not in captured.data

    def test_page_selection(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from conftest import make_pdf

        path = tmp_path / "multi.pdf"
        path.write_bytes(make_pdf(4))

        def run(*extra: str) -> int:
            fake = FakeTransport()
            monkeypatch.setattr(
                cli.Printer, "open", staticmethod(lambda **kwargs: Printer(fake))
            )
            assert cli.main(["print", str(path), *extra]) == 0
            return len(fake.data)

        assert run("--pages", "1") < run("--pages", "1-3")

    def test_invalid_page_spec_reports_an_error(
        self, captured: FakeTransport, pdf_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["print", str(pdf_path), "--pages", "9"]) == 1
        assert "エラー" in capsys.readouterr().err

    def test_rotation_changes_the_output(
        self, monkeypatch: pytest.MonkeyPatch, pdf_path: Path
    ) -> None:
        def run(*extra: str) -> bytes:
            fake = FakeTransport()
            monkeypatch.setattr(
                cli.Printer, "open", staticmethod(lambda **kwargs: Printer(fake))
            )
            assert cli.main(["print", str(pdf_path), *extra]) == 0
            return fake.data

        assert run() != run("--rotate", "90")

    def test_region_aware_is_the_default_for_pdf(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from conftest import make_pdf_with_image

        path = tmp_path / "paper.pdf"
        path.write_bytes(make_pdf_with_image())

        def run(*extra: str) -> bytes:
            fake = FakeTransport()
            monkeypatch.setattr(
                cli.Printer, "open", staticmethod(lambda **kwargs: Printer(fake))
            )
            assert cli.main(["print", str(path), *extra]) == 0
            return fake.data

        # 領域別 (既定) と、ページ全体を単純二値化した場合とで結果が変わる。
        assert run() != run("--no-dither")

    def test_photo_options_change_the_output(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        from conftest import make_pdf_with_image

        path = tmp_path / "paper.pdf"
        path.write_bytes(make_pdf_with_image())

        def run(*extra: str) -> bytes:
            fake = FakeTransport()
            monkeypatch.setattr(
                cli.Printer, "open", staticmethod(lambda **kwargs: Printer(fake))
            )
            assert cli.main(["print", str(path), *extra]) == 0
            return fake.data

        assert run("--photo-gamma", "1.0") != run("--photo-gamma", "2.2")
        assert run("--photo-dither", "bayer") != run("--photo-dither", "atkinson")

    def test_unknown_dither_method_is_rejected_by_the_parser(
        self, pdf_path: Path
    ) -> None:
        with pytest.raises(SystemExit):
            cli.main(["print", str(pdf_path), "--dither", "halftone"])

    def test_unknown_file_type_reports_an_error(
        self, captured: FakeTransport, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        path = tmp_path / "blob.dat"
        path.write_bytes(b"\x00\x01\x02" * 40)
        assert cli.main(["print", str(path)]) == 1
        assert "判別できない" in capsys.readouterr().err

    def test_missing_file_reports_an_error(
        self, captured: FakeTransport, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["print", "/nonexistent/report.pdf"]) == 1
        assert "見つかりません" in capsys.readouterr().err


class TestPaperCommands:
    def test_feed(self, captured: FakeTransport) -> None:
        assert cli.main(["feed", "2"]) == 0
        assert captured.data == b"\x1b\x64\x02"

    def test_cut(self, captured: FakeTransport) -> None:
        assert cli.main(["cut"]) == 0
        assert captured.data == b"\x1d\x56\x42\x28"

    def test_full_cut(self, captured: FakeTransport) -> None:
        assert cli.main(["cut", "--mode", "full"]) == 0
        assert captured.data == b"\x1d\x56\x41\x28"

    def test_drawer(self, captured: FakeTransport) -> None:
        assert cli.main(["drawer", "--pin", "5"]) == 0
        assert captured.data == b"\x1b\x70\x01\x32\x32"


class TestRawCommand:
    def test_sends_file_contents_verbatim(
        self, captured: FakeTransport, tmp_path: Path
    ) -> None:
        path = tmp_path / "payload.bin"
        path.write_bytes(b"\x1b\x40hello")
        assert cli.main(["raw", "--file", str(path)]) == 0
        assert captured.data == b"\x1b\x40hello"

    def test_empty_payload_is_rejected(
        self, captured: FakeTransport, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        path = tmp_path / "empty.bin"
        path.write_bytes(b"")
        assert cli.main(["raw", "--file", str(path)]) == 1
        assert "データがありません" in capsys.readouterr().err


class TestStatusCommand:
    def test_reports_ready_printer(
        self, captured: FakeTransport, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["status"]) == 0
        assert "印字可能" in capsys.readouterr().out

    def test_returns_non_zero_when_not_ready(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # カバーが開いている応答を返させる。
        fake = FakeTransport(responses=[b"\x16", b"\x16", b"\x12", b"\x12"])
        monkeypatch.setattr(
            cli.Printer, "open", staticmethod(lambda **kwargs: Printer(fake))
        )
        assert cli.main(["status"]) == 2
        assert "カバー" in capsys.readouterr().out


class TestPreviewCommand:
    def test_text_preview_writes_an_image(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        out = tmp_path / "nested" / "preview.png"
        assert cli.main(["preview", "text", "日本語のプレビュー", "-o", str(out)]) == 0
        assert out.exists()
        assert str(out) in capsys.readouterr().out

    def test_text_preview_does_not_touch_the_printer(
        self, captured: FakeTransport, tmp_path: Path
    ) -> None:
        # 感熱紙を消費しないことがプレビューの存在意義。
        cli.main(["preview", "text", "あ", "-o", str(tmp_path / "p.png")])
        assert captured.data == b""

    def test_preview_respects_width(self, tmp_path: Path) -> None:
        from PIL import Image

        out = tmp_path / "p.png"
        cli.main(["--width", "384", "preview", "text", "あ", "-o", str(out)])
        with Image.open(out) as image:
            assert image.width == 384

    def test_output_path_without_an_extension_reports_an_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # 拡張子が無いと Pillow が形式を決められない。traceback ではなく説明を出す。
        assert cli.main(["preview", "text", "あ", "-o", str(tmp_path / "preview")]) == 1
        assert "書き出せません" in capsys.readouterr().err

    def test_unwritable_output_path_reports_an_error(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.main(["preview", "text", "あ", "-o", "/proc/nope/preview.png"]) == 1
        assert "書き出せません" in capsys.readouterr().err

    def test_pdf_preview_stacks_every_page(self, tmp_path: Path) -> None:
        from PIL import Image

        from conftest import make_pdf

        source = tmp_path / "multi.pdf"
        source.write_bytes(make_pdf(3))

        def preview(*extra: str) -> tuple[int, int]:
            out = tmp_path / f"preview{len(extra)}.png"
            assert cli.main(["preview", "pdf", str(source), "-o", str(out), *extra]) == 0
            with Image.open(out) as image:
                return image.size

        full_width, full_height = preview()
        assert full_width == 576
        one_width, one_height = preview("--pages", "1")
        assert one_width == 576
        assert full_height > one_height  # 3 ページ分は 1 ページ分より高い

    def test_pdf_preview_does_not_touch_the_printer(
        self, captured: FakeTransport, tmp_path: Path, pdf_path: Path
    ) -> None:
        cli.main(["preview", "pdf", str(pdf_path), "-o", str(tmp_path / "p.png")])
        assert captured.data == b""

    def test_image_preview_writes_an_image(self, tmp_path: Path) -> None:
        from PIL import Image

        source = tmp_path / "logo.png"
        Image.new("L", (32, 8), 0).save(source)
        out = tmp_path / "preview.png"
        assert cli.main(["preview", "image", str(source), "-o", str(out)]) == 0
        with Image.open(out) as image:
            assert image.width == 576


class TestDevicesCommand:
    def test_lists_sections(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        from itpp068 import device

        monkeypatch.setattr(
            cli.device,
            "find_devices",
            lambda **kwargs: [
                device.DeviceInfo(
                    vendor_id=device.VENDOR_ID,
                    product_id=device.PRODUCT_ID,
                    bus=0,
                    address=7,
                    interface=0,
                    endpoint_out=0x02,
                    endpoint_in=0x81,
                    serial="544336595922556306",
                )
            ],
        )
        monkeypatch.setattr(cli.device, "cups_devices", list)
        monkeypatch.setattr(cli.device, "cups_queues", list)
        assert cli.main(["devices"]) == 0
        out = capsys.readouterr().out
        assert "USB プリンタ" in out
        assert "544336595922556306" in out

    def test_reports_failure_when_nothing_is_found(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setattr(cli.device, "find_devices", lambda **kwargs: [])
        monkeypatch.setattr(cli.device, "cups_devices", list)
        monkeypatch.setattr(cli.device, "cups_queues", list)
        assert cli.main(["devices"]) == 1
        assert "見つかりません" in capsys.readouterr().out
