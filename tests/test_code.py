"""QR コード・PDF417・1 次元バーコードのコマンド生成テスト。"""

from __future__ import annotations

import pytest

from itpp068 import code
from itpp068.errors import BarcodeDataError


class TestQrCode:
    def test_full_command_sequence(self) -> None:
        # モデル → モジュールサイズ → 誤り訂正 → データ格納 → 印字 の 5 コマンド。
        assert code.qr_code("AB", size=4, error_correction="H", model=2) == (
            b"\x1d\x28\x6b\x04\x00\x31\x41\x32\x00"  # モデル 2
            b"\x1d\x28\x6b\x03\x00\x31\x43\x04"  # モジュールサイズ 4
            b"\x1d\x28\x6b\x03\x00\x31\x45\x33"  # 誤り訂正 H (51)
            b"\x1d\x28\x6b\x05\x00\x31\x50\x30AB"  # データ格納 (pL = 2 + 3)
            b"\x1d\x28\x6b\x03\x00\x31\x51\x30"  # 印字
        )

    def test_model_1_uses_parameter_49(self) -> None:
        assert code.qr_code("A", model=1).startswith(b"\x1d\x28\x6b\x04\x00\x31\x41\x31\x00")

    @pytest.mark.parametrize(
        ("level", "value"), [("L", 0x30), ("M", 0x31), ("Q", 0x32), ("H", 0x33)]
    )
    def test_error_correction_levels(self, level: str, value: int) -> None:
        expected = bytes([0x1D, 0x28, 0x6B, 0x03, 0x00, 0x31, 0x45, value])
        assert expected in code.qr_code("A", error_correction=level)  # type: ignore[arg-type]

    def test_length_prefix_is_little_endian_for_long_data(self) -> None:
        payload = "A" * 300
        command = code.qr_code(payload)
        # pL + pH * 256 = データ長 + 3 = 303 = 0x012F
        assert b"\x1d\x28\x6b\x2f\x01\x31\x50\x30" in command

    def test_japanese_is_encoded_as_utf8_by_default(self) -> None:
        command = code.qr_code("あ")
        assert "あ".encode() in command

    def test_encoding_can_be_overridden(self) -> None:
        command = code.qr_code("あ", encoding="shift_jis")
        assert "あ".encode("shift_jis") in command

    def test_accepts_raw_bytes(self) -> None:
        assert b"\x00\xff" in code.qr_code(b"\x00\xff")

    def test_rejects_empty_data(self) -> None:
        with pytest.raises(BarcodeDataError, match="空"):
            code.qr_code("")

    def test_accepts_data_at_the_size_limit(self) -> None:
        assert code.qr_code("A" * code.QR_MAX_BYTES)

    def test_rejects_data_over_the_size_limit(self) -> None:
        with pytest.raises(BarcodeDataError, match="長すぎます"):
            code.qr_code("A" * (code.QR_MAX_BYTES + 1))

    @pytest.mark.parametrize("size", [0, 17])
    def test_rejects_size_out_of_range(self, size: int) -> None:
        with pytest.raises(BarcodeDataError, match="size"):
            code.qr_code("A", size=size)

    def test_rejects_unknown_error_correction(self) -> None:
        with pytest.raises(BarcodeDataError, match="error_correction"):
            code.qr_code("A", error_correction="X")  # type: ignore[arg-type]

    def test_rejects_unknown_model(self) -> None:
        with pytest.raises(BarcodeDataError, match="model"):
            code.qr_code("A", model=3)  # type: ignore[arg-type]


class TestPdf417:
    def test_command_sequence_ends_with_print(self) -> None:
        command = code.pdf417("HELLO")
        assert command.endswith(b"\x1d\x28\x6b\x03\x00\x30\x51\x30")

    def test_stores_data_with_correct_length(self) -> None:
        assert b"\x1d\x28\x6b\x08\x00\x30\x50\x30HELLO" in code.pdf417("HELLO")

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"columns": 31}, "columns"),
            ({"rows": 2}, "rows"),
            ({"module_width": 1}, "module_width"),
            ({"module_height": 9}, "module_height"),
            ({"error_correction": 9}, "error_correction"),
        ],
    )
    def test_rejects_out_of_range_options(self, kwargs: dict[str, int], message: str) -> None:
        with pytest.raises(BarcodeDataError, match=message):
            code.pdf417("A", **kwargs)  # type: ignore[arg-type]

    def test_rejects_empty_data(self) -> None:
        with pytest.raises(BarcodeDataError, match="空"):
            code.pdf417("")


class TestCheckDigit:
    @pytest.mark.parametrize(
        ("body", "expected"),
        [
            # 右端の桁から数えて奇数番目を 3 倍して合計し、10 の補数を取る。
            ("491234567890", "4"),  # 6+9+24+7+18+5+12+3+6+1+27+4 = 116
            ("978020137962", "4"),  # ISBN-13: 合計 96
            ("400000000000", "6"),  # 合計 4
            ("490177701868", "6"),  # JAN13 の例
        ],
    )
    def test_known_check_digits(self, body: str, expected: str) -> None:
        assert code.ean_check_digit(body) == expected

    @pytest.mark.parametrize("body", ["491234567890", "4912345", "01234567890"])
    def test_check_digit_makes_the_full_code_self_consistent(self, body: str) -> None:
        # 完成した符号を検証すると、重み付き合計が 10 の倍数になる。
        # 検証時はチェックディジット (右端) が重み 1、その左隣が 3 になる。
        full = body + code.ean_check_digit(body)
        total = sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(reversed(full)))
        assert total % 10 == 0

    def test_ean8_uses_the_same_rule(self) -> None:
        # EAN-8 も「右端の本体桁が 3 倍」で、EAN-13 と同じ計算になる。
        assert code.ean_check_digit("4912345") == "6"

    def test_rejects_non_digits(self) -> None:
        with pytest.raises(BarcodeDataError, match="数字"):
            code.ean_check_digit("12345A")


class TestBarcodeNormalization:
    def test_jan13_appends_check_digit(self) -> None:
        assert code.normalize_barcode_data("491234567890", "jan13") == "4912345678904"

    def test_jan13_accepts_correct_check_digit(self) -> None:
        assert code.normalize_barcode_data("4912345678904", "jan13") == "4912345678904"

    def test_jan13_rejects_wrong_check_digit(self) -> None:
        with pytest.raises(BarcodeDataError, match="チェックディジット"):
            code.normalize_barcode_data("4912345678905", "jan13")

    @pytest.mark.parametrize("digits", ["49123456789", "49123456789012"])
    def test_jan13_rejects_wrong_length(self, digits: str) -> None:
        with pytest.raises(BarcodeDataError, match="12 桁"):
            code.normalize_barcode_data(digits, "jan13")

    def test_jan8_appends_check_digit(self) -> None:
        assert code.normalize_barcode_data("4912345", "jan8") == "49123456"

    def test_upca_appends_check_digit(self) -> None:
        assert len(code.normalize_barcode_data("01234567890", "upca")) == 12

    def test_code128_gets_code_set_b_prefix(self) -> None:
        assert code.normalize_barcode_data("HELLO", "code128") == "{BHELLO"

    def test_code128_keeps_explicit_code_set(self) -> None:
        assert code.normalize_barcode_data("{C1234", "code128") == "{C1234"

    def test_code128_rejects_non_ascii(self) -> None:
        with pytest.raises(BarcodeDataError, match="ASCII"):
            code.normalize_barcode_data("あ", "code128")

    def test_code39_strips_delimiters(self) -> None:
        assert code.normalize_barcode_data("*ABC*", "code39") == "ABC"

    def test_code39_rejects_lowercase(self) -> None:
        with pytest.raises(BarcodeDataError, match="使えない文字"):
            code.normalize_barcode_data("abc", "code39")

    def test_itf_requires_even_digits(self) -> None:
        assert code.normalize_barcode_data("1234", "itf") == "1234"
        with pytest.raises(BarcodeDataError, match="偶数桁"):
            code.normalize_barcode_data("123", "itf")

    def test_codabar_requires_guard_characters(self) -> None:
        assert code.normalize_barcode_data("A123B", "codabar") == "A123B"
        with pytest.raises(BarcodeDataError, match="A/B/C/D"):
            code.normalize_barcode_data("123", "codabar")

    def test_rejects_empty_data(self) -> None:
        with pytest.raises(BarcodeDataError, match="空"):
            code.normalize_barcode_data("", "code128")

    def test_rejects_unknown_kind(self) -> None:
        with pytest.raises(BarcodeDataError, match="未対応"):
            code.normalize_barcode_data("123", "qr")  # type: ignore[arg-type]


class TestBarcodeCommand:
    def test_full_command_for_jan13(self) -> None:
        assert code.barcode("491234567890", kind="jan13", height=80, module_width=3) == (
            b"\x1d\x68\x50"  # GS h  高さ 80
            b"\x1d\x77\x03"  # GS w  モジュール幅 3
            b"\x1d\x48\x02"  # GS H  HRI 下
            b"\x1d\x66\x00"  # GS f  HRI フォント A
            b"\x1d\x6b\x43\x0d4912345678904"  # GS k  JAN13 / 13 文字
        )

    def test_code128_includes_code_set_prefix_in_length(self) -> None:
        command = code.barcode("OK", kind="code128")
        assert command.endswith(b"\x1d\x6b\x49\x04{BOK")

    @pytest.mark.parametrize(
        ("hri", "value"), [("none", 0), ("above", 1), ("below", 2), ("both", 3)]
    )
    def test_hri_positions(self, hri: str, value: int) -> None:
        assert bytes([0x1D, 0x48, value]) in code.barcode("OK", hri=hri)  # type: ignore[arg-type]

    def test_hri_font_b(self) -> None:
        assert b"\x1d\x66\x01" in code.barcode("OK", hri_font_b=True)

    @pytest.mark.parametrize("height", [0, 256])
    def test_rejects_height_out_of_range(self, height: int) -> None:
        with pytest.raises(BarcodeDataError, match="height"):
            code.barcode("OK", height=height)

    @pytest.mark.parametrize("module_width", [1, 7])
    def test_rejects_module_width_out_of_range(self, module_width: int) -> None:
        with pytest.raises(BarcodeDataError, match="module_width"):
            code.barcode("OK", module_width=module_width)

    def test_rejects_unknown_hri(self) -> None:
        with pytest.raises(BarcodeDataError, match="hri"):
            code.barcode("OK", hri="beside")  # type: ignore[arg-type]

    def test_rejects_data_longer_than_255(self) -> None:
        with pytest.raises(BarcodeDataError, match="長すぎます"):
            code.barcode("A" * 260, kind="code93")

    def test_all_advertised_kinds_produce_a_command(self) -> None:
        samples = {
            "upca": "01234567890",
            "upce": "012345",
            "jan13": "491234567890",
            "ean13": "491234567890",
            "jan8": "4912345",
            "ean8": "4912345",
            "code39": "ABC123",
            "itf": "1234",
            "codabar": "A123B",
            "code93": "ABC123",
            "code128": "ABC123",
        }
        assert set(samples) == set(code.BARCODE_KINDS)
        for kind, data in samples.items():
            assert code.barcode(data, kind=kind).startswith(b"\x1d\x68")  # type: ignore[arg-type]
