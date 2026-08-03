"""ラスタ画像変換 (``GS v 0``) のテスト。

ESC/POS のビットは「1 = 黒 (印字)」、Pillow のモード ``"1"`` は「1 = 白」なので、
反転が正しく行われているかを既知の小さな画像で確かめる。
"""

from __future__ import annotations

import pytest
from PIL import Image

from itpp068 import raster
from itpp068.errors import ImageError


def bitmap(rows: list[str]) -> Image.Image:
    """``'#'`` を黒、``' '`` を白としてモード ``"1"`` の画像を作る。"""
    width, height = len(rows[0]), len(rows)
    image = Image.new("1", (width, height), 1)
    for y, row in enumerate(rows):
        for x, char in enumerate(row):
            if char == "#":
                image.putpixel((x, y), 0)
    return image


class TestRasterPayload:
    def test_left_half_black_becomes_high_bits(self) -> None:
        # 左 4 ドットが黒 → ESC/POS では上位 4 ビットが 1 → 0xF0
        assert raster.raster_payload(bitmap(["####    "])) == b"\xf0"

    def test_all_white_is_all_zero(self) -> None:
        assert raster.raster_payload(bitmap(["        "])) == b"\x00"

    def test_all_black_is_all_ones(self) -> None:
        assert raster.raster_payload(bitmap(["########"])) == b"\xff"

    def test_rows_are_concatenated_in_order(self) -> None:
        payload = raster.raster_payload(bitmap(["#       ", "       #"]))
        assert payload == b"\x80\x01"

    def test_multi_byte_rows_keep_stride(self) -> None:
        payload = raster.raster_payload(bitmap(["#" * 8 + " " * 8, " " * 8 + "#" * 8]))
        assert payload == b"\xff\x00\x00\xff"

    def test_rejects_non_binary_mode(self) -> None:
        with pytest.raises(ImageError, match="モード"):
            raster.raster_payload(Image.new("L", (8, 1), 255))

    def test_rejects_width_not_multiple_of_eight(self) -> None:
        with pytest.raises(ImageError, match="8 の倍数"):
            raster.raster_payload(Image.new("1", (7, 1), 1))


class TestRasterCommands:
    def test_single_chunk_has_one_header(self) -> None:
        chunks = list(raster.raster_commands(bitmap(["########"] * 4)))
        assert len(chunks) == 1
        assert chunks[0] == b"\x1d\x76\x30\x00\x01\x00\x04\x00" + b"\xff" * 4

    def test_splits_at_chunk_boundary(self) -> None:
        image = bitmap(["########"] * 5)
        chunks = list(raster.raster_commands(image, chunk_rows=2))
        assert [chunk[6] for chunk in chunks] == [2, 2, 1]  # 各ヘッダの yL
        assert sum(len(chunk) - 8 for chunk in chunks) == 5

    def test_exact_multiple_of_chunk_rows_has_no_empty_trailer(self) -> None:
        chunks = list(raster.raster_commands(bitmap(["########"] * 4), chunk_rows=2))
        assert len(chunks) == 2

    def test_rejects_zero_chunk_rows(self) -> None:
        with pytest.raises(ImageError, match="chunk_rows"):
            list(raster.raster_commands(bitmap(["########"]), chunk_rows=0))


class TestPrepareImage:
    def test_narrow_image_is_padded_to_byte_multiple(self) -> None:
        prepared = raster.prepare_image(Image.new("L", (5, 3), 0), dither=False)
        assert prepared.size == (8, 3)
        assert prepared.mode == "1"

    def test_exactly_print_width_is_unchanged(self) -> None:
        prepared = raster.prepare_image(
            Image.new("L", (raster.PRINT_WIDTH_DOTS, 2), 0), dither=False
        )
        assert prepared.width == raster.PRINT_WIDTH_DOTS

    def test_wider_than_max_width_is_scaled_down_preserving_aspect(self) -> None:
        prepared = raster.prepare_image(Image.new("L", (1152, 200), 0), dither=False)
        assert prepared.width == raster.PRINT_WIDTH_DOTS
        assert prepared.height == 100

    def test_single_pixel_image_survives(self) -> None:
        prepared = raster.prepare_image(Image.new("L", (1, 1), 0), dither=False)
        assert prepared.size == (8, 1)

    def test_padding_is_white_not_black(self) -> None:
        # パディングが黒だと、狭い画像の右側に黒帯が出てしまう。
        prepared = raster.prepare_image(Image.new("L", (1, 1), 0), dither=False)
        assert raster.raster_payload(prepared) == b"\x80"

    def test_threshold_controls_binarization(self) -> None:
        gray = Image.new("L", (8, 1), 100)
        assert raster.raster_payload(
            raster.prepare_image(gray, dither=False, threshold=50)
        ) == b"\x00"
        assert raster.raster_payload(
            raster.prepare_image(gray, dither=False, threshold=200)
        ) == b"\xff"

    def test_invert_flips_black_and_white(self) -> None:
        white = Image.new("L", (8, 1), 255)
        assert raster.raster_payload(raster.prepare_image(white, dither=False)) == b"\x00"
        assert (
            raster.raster_payload(raster.prepare_image(white, dither=False, invert=True))
            == b"\xff"
        )

    def test_transparent_area_becomes_white(self) -> None:
        # 透明を黒として扱うと、ロゴの背景が真っ黒に印字されてしまう。
        transparent = Image.new("RGBA", (8, 1), (0, 0, 0, 0))
        prepared = raster.prepare_image(transparent, dither=False)
        assert raster.raster_payload(prepared) == b"\x00"

    @pytest.mark.parametrize(
        ("align", "expected"),
        [
            # 幅 16 のキャンバスに幅 2 の黒画像を置く。
            ("left", b"\xc0\x00"),  # x=0,1
            ("center", b"\x01\x80"),  # x=7,8 ((16-2)//2 = 7)
            ("right", b"\x00\x03"),  # x=14,15
        ],
    )
    def test_canvas_align_positions_image(self, align: str, expected: bytes) -> None:
        black = Image.new("L", (2, 1), 0)
        prepared = raster.prepare_image(
            black, dither=False, canvas_width=16, align=align  # type: ignore[arg-type]
        )
        assert raster.raster_payload(prepared) == expected

    def test_rejects_canvas_narrower_than_image(self) -> None:
        with pytest.raises(ImageError, match="canvas_width"):
            raster.prepare_image(Image.new("L", (32, 1), 0), canvas_width=16)

    def test_rejects_unknown_align(self) -> None:
        with pytest.raises(ImageError, match="align"):
            raster.prepare_image(
                Image.new("L", (2, 1), 0), canvas_width=16, align="middle"  # type: ignore[arg-type]
            )

    @pytest.mark.parametrize("threshold", [-1, 256])
    def test_rejects_threshold_out_of_range(self, threshold: int) -> None:
        with pytest.raises(ImageError, match="threshold"):
            raster.prepare_image(Image.new("L", (8, 1), 0), threshold=threshold)

    def test_rejects_non_positive_max_width(self) -> None:
        with pytest.raises(ImageError, match="max_width"):
            raster.prepare_image(Image.new("L", (8, 1), 0), max_width=0)

    def test_rejects_missing_file(self, tmp_path: object) -> None:
        with pytest.raises(ImageError, match="見つかりません"):
            raster.prepare_image("/nonexistent/logo.png")

    def test_reads_image_from_path(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        path = tmp_path / "black.png"
        Image.new("L", (8, 1), 0).save(path)
        assert raster.raster_payload(raster.prepare_image(path, dither=False)) == b"\xff"


class TestSolidBar:
    def test_produces_black_bar_of_requested_size(self) -> None:
        bar = raster.solid_bar(16, 2)
        assert bar.size == (16, 2)
        assert raster.raster_payload(bar) == b"\xff\xff\xff\xff"

    def test_width_is_padded_to_byte_multiple_with_white(self) -> None:
        bar = raster.solid_bar(4, 1)
        assert bar.width == 8
        assert raster.raster_payload(bar) == b"\xf0"

    @pytest.mark.parametrize(("width", "height"), [(0, 1), (1, 0), (-1, 1)])
    def test_rejects_non_positive_dimensions(self, width: int, height: int) -> None:
        with pytest.raises(ImageError, match="1 以上"):
            raster.solid_bar(width, height)


def test_image_bytes_matches_manual_composition() -> None:
    image = Image.new("L", (8, 3), 0)
    expected = b"".join(
        raster.raster_commands(raster.prepare_image(image, dither=False))
    )
    assert raster.image_bytes(image, dither=False) == expected
