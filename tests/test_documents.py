"""ファイル種別の判定と読み込みのテスト。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from conftest import make_pdf
from itpp068 import documents
from itpp068.documents import UnsupportedDocumentError


class TestDetectKind:
    def test_pdf(self, tmp_path: Path) -> None:
        path = tmp_path / "report.pdf"
        path.write_bytes(make_pdf(1))
        assert documents.detect_kind(path) == "pdf"

    def test_pdf_without_the_extension(self, tmp_path: Path) -> None:
        # 拡張子ではなく中身で判定するので、拡張子が無くても PDF と分かる。
        path = tmp_path / "report"
        path.write_bytes(make_pdf(1))
        assert documents.detect_kind(path) == "pdf"

    def test_pdf_with_a_misleading_extension(self, tmp_path: Path) -> None:
        path = tmp_path / "report.txt"
        path.write_bytes(make_pdf(1))
        assert documents.detect_kind(path) == "pdf"

    @pytest.mark.parametrize("suffix", [".png", ".jpg", ".bmp", ".gif"])
    def test_images(self, tmp_path: Path, suffix: str) -> None:
        path = tmp_path / f"logo{suffix}"
        Image.new("RGB", (16, 16), (0, 0, 0)).save(path)
        assert documents.detect_kind(path) == "image"

    def test_image_with_a_misleading_extension(self, tmp_path: Path) -> None:
        path = tmp_path / "logo.txt"
        Image.new("RGB", (16, 16), (0, 0, 0)).save(path, format="PNG")
        assert documents.detect_kind(path) == "image"

    @pytest.mark.parametrize(
        ("name", "content"),
        [
            ("memo.txt", "こんにちは"),
            ("readme.md", "# 見出し\n\n本文"),
            ("data.csv", "a,b\n1,2"),
            ("noext", "拡張子のないテキスト"),
        ],
    )
    def test_text(self, tmp_path: Path, name: str, content: str) -> None:
        path = tmp_path / name
        path.write_text(content, encoding="utf-8")
        assert documents.detect_kind(path) == "text"

    def test_shift_jis_text(self, tmp_path: Path) -> None:
        path = tmp_path / "memo.txt"
        path.write_bytes("日本語のテキスト".encode("cp932"))
        assert documents.detect_kind(path) == "text"

    def test_missing_file(self) -> None:
        with pytest.raises(UnsupportedDocumentError, match="見つかりません"):
            documents.detect_kind("/nonexistent/report.pdf")

    def test_empty_file(self, tmp_path: Path) -> None:
        path = tmp_path / "empty.txt"
        path.write_bytes(b"")
        with pytest.raises(UnsupportedDocumentError, match="空"):
            documents.detect_kind(path)

    def test_binary_garbage(self, tmp_path: Path) -> None:
        path = tmp_path / "blob.bin"
        path.write_bytes(bytes(range(256)) * 4)
        with pytest.raises(UnsupportedDocumentError, match="判別できない"):
            documents.detect_kind(path)

    def test_binary_containing_nul_is_not_text(self, tmp_path: Path) -> None:
        # cp932 は 0x80 や 0xFF を単独文字として受け入れるため、デコードが通っても
        # テキストとは限らない。NUL が 1 つでもあればバイナリとして弾く。
        # 制御文字の割合だけでは判定できない量にして、NUL の規則だけを試す。
        path = tmp_path / "blob.dat"
        path.write_bytes(b"hello world, this looks like plain text\x00" * 4)
        with pytest.raises(UnsupportedDocumentError, match="判別できない"):
            documents.detect_kind(path)

    def test_binary_with_many_control_characters_is_not_text(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "blob.dat"
        path.write_bytes(b"\x01\x02\x03\x04\x05" * 20)
        with pytest.raises(UnsupportedDocumentError, match="判別できない"):
            documents.detect_kind(path)

    def test_text_with_tabs_and_newlines_is_still_text(self, tmp_path: Path) -> None:
        path = tmp_path / "table.tsv"
        path.write_text("a\tb\r\nc\td\n", encoding="utf-8")
        assert documents.detect_kind(path) == "text"

    def test_undecodable_file_with_a_text_extension(self, tmp_path: Path) -> None:
        # 拡張子がテキストなら、判別失敗の理由を文字コードの話として説明する。
        path = tmp_path / "memo.txt"
        path.write_bytes(b"abc\xe0")  # utf-8 でも cp932 でも解釈できない
        with pytest.raises(UnsupportedDocumentError, match="文字コード"):
            documents.detect_kind(path)


class TestReadText:
    def test_reads_utf8(self, tmp_path: Path) -> None:
        path = tmp_path / "memo.txt"
        path.write_text("日本語\n2 行目", encoding="utf-8")
        assert documents.read_text(path) == "日本語\n2 行目"

    def test_reads_shift_jis(self, tmp_path: Path) -> None:
        path = tmp_path / "memo.txt"
        path.write_bytes("日本語".encode("cp932"))
        assert documents.read_text(path) == "日本語"

    def test_reports_an_undecodable_file(self, tmp_path: Path) -> None:
        path = tmp_path / "memo.txt"
        path.write_bytes(b"abc\xe0")  # utf-8 でも cp932 でも解釈できない
        with pytest.raises(UnsupportedDocumentError, match="文字コード"):
            documents.read_text(path)
