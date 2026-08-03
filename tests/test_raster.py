"""ラスタ画像変換 (``GS v 0``) のテスト。

ESC/POS のビットは「1 = 黒 (印字)」、Pillow のモード ``"1"`` は「1 = 白」なので、
反転が正しく行われているかを既知の小さな画像で確かめる。
"""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw, ImageFilter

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


def gradient(width: int = 64, height: int = 16) -> Image.Image:
    """左から右へ黒→白の階調画像。二値化方式の違いが出やすい。"""
    image = Image.new("L", (width, height))
    image.putdata([round(x * 255 / (width - 1)) for _ in range(height) for x in range(width)])
    return image


def black_ratio(image: Image.Image) -> float:
    """黒画素の割合。"""
    gray = image.convert("L")
    return sum(gray.histogram()[:128]) / (gray.width * gray.height)


class TestNormalizeDither:
    def test_bool_maps_to_the_previous_behaviour(self) -> None:
        # 以前の API は bool だったので、その意味を保つ。
        assert raster.normalize_dither(True) == "floyd-steinberg"
        assert raster.normalize_dither(False) == "none"

    @pytest.mark.parametrize("method", raster.DITHER_METHODS)
    def test_names_pass_through(self, method: str) -> None:
        assert raster.normalize_dither(method) == method  # type: ignore[arg-type]

    def test_rejects_an_unknown_method(self) -> None:
        with pytest.raises(ImageError, match="未対応の二値化方式"):
            raster.normalize_dither("halftone")  # type: ignore[arg-type]


class TestAdjustTone:
    def test_gamma_one_changes_nothing(self) -> None:
        source = gradient()
        assert raster.adjust_tone(source, gamma=1.0).tobytes() == source.tobytes()

    def test_gamma_above_one_brightens(self) -> None:
        source = gradient()
        brighter = raster.adjust_tone(source, gamma=1.8)
        assert sum(brighter.histogram()[i] * i for i in range(256)) > sum(
            source.histogram()[i] * i for i in range(256)
        )

    def test_gamma_below_one_darkens(self) -> None:
        source = gradient()
        darker = raster.adjust_tone(source, gamma=0.5)
        assert sum(darker.histogram()[i] * i for i in range(256)) < sum(
            source.histogram()[i] * i for i in range(256)
        )

    def test_sharpen_boosts_an_edge(self) -> None:
        # アンシャープマスクは輪郭を強調するので、段差のある画像で試す。
        # 線形グラデーションは二階微分が 0 なので変化しない。
        edge = Image.new("L", (32, 8), 255)
        edge.paste(Image.new("L", (16, 8), 96), (0, 0))
        blurred = edge.filter(ImageFilter.GaussianBlur(1.5))
        sharpened = raster.adjust_tone(blurred, sharpen=1.5)
        assert sharpened.tobytes() != blurred.tobytes()
        # 段差の両側のコントラストが広がる。
        before = blurred.getpixel((17, 4)) - blurred.getpixel((14, 4))
        after = sharpened.getpixel((17, 4)) - sharpened.getpixel((14, 4))
        assert after > before

    def test_sharpen_zero_changes_nothing(self) -> None:
        source = gradient()
        assert raster.adjust_tone(source, sharpen=0.0).tobytes() == source.tobytes()

    @pytest.mark.parametrize("gamma", [0, -1])
    def test_rejects_non_positive_gamma(self, gamma: float) -> None:
        with pytest.raises(ImageError, match="gamma"):
            raster.adjust_tone(gradient(), gamma=gamma)

    def test_rejects_negative_sharpen(self) -> None:
        with pytest.raises(ImageError, match="sharpen"):
            raster.adjust_tone(gradient(), sharpen=-1)


class TestBinarize:
    @pytest.mark.parametrize("method", raster.DITHER_METHODS)
    def test_every_method_returns_a_bilevel_image(self, method: str) -> None:
        result = raster.binarize(gradient(), dither=method)  # type: ignore[arg-type]
        assert result.mode == "1"
        assert result.size == (64, 16)

    def test_threshold_crushes_a_gradient(self) -> None:
        # しきい値では中間調が失われ、左半分がすべて黒になる。
        result = raster.binarize(gradient(), dither="none", threshold=128)
        assert black_ratio(result) == pytest.approx(0.5, abs=0.02)

    @pytest.mark.parametrize("method", ["floyd-steinberg", "atkinson", "bayer"])
    def test_dithering_preserves_the_gradient(self, method: str) -> None:
        # ディザなら、階調に応じて黒画素の密度が左から右へ減る。
        result = raster.binarize(gradient(256, 8), dither=method).convert("L")  # type: ignore[arg-type]
        left = black_ratio(result.crop((0, 0, 64, 8)))
        right = black_ratio(result.crop((192, 0, 256, 8)))
        assert left > right + 0.4

    def test_floyd_steinberg_reproduces_the_average_tone(self) -> None:
        # 誤差をすべて拡散するので、平坦面の黒画素比率は理論値に一致する。
        for level in (64, 128, 200):
            flat = Image.new("L", (128, 64), level)
            result = raster.binarize(flat, dither="floyd-steinberg")
            assert black_ratio(result) == pytest.approx((255 - level) / 255, abs=0.02)

    def test_atkinson_raises_contrast_by_discarding_error(self) -> None:
        """Atkinson の定義的な性質: 誤差の 2/8 を捨ててコントラストを強める。

        平均濃度の正確さを犠牲にして、明部はより白く、暗部はより黒くなる。
        誤差を全部配ってしまうと Floyd-Steinberg と区別がつかなくなる。
        """
        def ratios(level: int) -> tuple[float, float]:
            flat = Image.new("L", (128, 64), level)
            return (
                black_ratio(raster.binarize(flat, dither="atkinson")),
                black_ratio(raster.binarize(flat, dither="floyd-steinberg")),
            )

        light_atkinson, light_floyd = ratios(200)
        assert light_atkinson < light_floyd - 0.03, "明部が Floyd より白くなっていません"

        dark_atkinson, dark_floyd = ratios(64)
        assert dark_atkinson > dark_floyd + 0.03, "暗部が Floyd より黒くなっていません"

    def test_bayer_is_periodic(self) -> None:
        # 組織的ディザなので、平坦な面では 8 画素周期の模様になる。
        flat = Image.new("L", (32, 16), 128)
        result = raster.binarize(flat, dither="bayer").convert("L")
        assert result.crop((0, 0, 8, 8)).tobytes() == result.crop((8, 0, 16, 8)).tobytes()

    def test_all_black_stays_black_for_every_method(self) -> None:
        black = Image.new("L", (16, 16), 0)
        for method in raster.DITHER_METHODS:
            assert black_ratio(raster.binarize(black, dither=method)) == 1.0  # type: ignore[arg-type]

    def test_all_white_stays_white_for_every_method(self) -> None:
        white = Image.new("L", (16, 16), 255)
        for method in raster.DITHER_METHODS:
            assert black_ratio(raster.binarize(white, dither=method)) == 0.0  # type: ignore[arg-type]

    def test_rejects_threshold_out_of_range(self) -> None:
        with pytest.raises(ImageError, match="threshold"):
            raster.binarize(gradient(), dither="none", threshold=256)


class TestBinarizeMixed:
    def make_page(self) -> tuple[Image.Image, tuple[int, int, int, int]]:
        """左に階調画像、右に文字相当の細い黒線を置いたページを作る。"""
        page = Image.new("L", (128, 32), 255)
        page.paste(gradient(64, 32), (0, 0))
        draw = ImageDraw.Draw(page)
        for y in range(4, 28, 6):
            draw.line((70, y, 120, y), fill=0, width=1)
        return page, (0, 0, 64, 32)

    def test_photo_region_keeps_its_gradient(self) -> None:
        page, box = self.make_page()
        result = raster.binarize_mixed(page, [box], threshold=190).convert("L")
        left = black_ratio(result.crop((0, 0, 16, 32)))
        right = black_ratio(result.crop((48, 0, 64, 32)))
        assert left > right + 0.4, "写真領域の階調が失われています"

    def test_text_region_is_thresholded(self) -> None:
        page, box = self.make_page()
        mixed = raster.binarize_mixed(page, [box], threshold=190)
        plain = raster.binarize(page, dither="none", threshold=190)
        # 写真の外側はしきい値のみの結果と一致する。
        assert mixed.convert("L").crop((64, 0, 128, 32)).tobytes() == (
            plain.convert("L").crop((64, 0, 128, 32)).tobytes()
        )

    def test_without_boxes_it_is_plain_thresholding(self) -> None:
        page, _ = self.make_page()
        assert raster.binarize_mixed(page, [], threshold=190).tobytes() == (
            raster.binarize(page, dither="none", threshold=190).tobytes()
        )

    def test_boxes_outside_the_image_are_clipped(self) -> None:
        page, _ = self.make_page()
        assert raster.binarize_mixed(page, [(-50, -50, 500, 500)], threshold=190)

    def test_degenerate_boxes_are_skipped(self) -> None:
        page, _ = self.make_page()
        result = raster.binarize_mixed(page, [(10, 10, 10, 10), (5, 5, 4, 20)], threshold=190)
        assert result.tobytes() == raster.binarize(page, dither="none", threshold=190).tobytes()

    def test_photo_gamma_changes_the_result(self) -> None:
        page, box = self.make_page()
        dark = raster.binarize_mixed(page, [box], photo_gamma=1.0)
        light = raster.binarize_mixed(page, [box], photo_gamma=2.0)
        assert black_ratio(light) < black_ratio(dark)

    def test_photo_dither_method_is_honoured(self) -> None:
        page, box = self.make_page()
        assert raster.binarize_mixed(page, [box], photo_dither="bayer").tobytes() != (
            raster.binarize_mixed(page, [box], photo_dither="atkinson").tobytes()
        )

    def test_returns_a_bilevel_image(self) -> None:
        page, box = self.make_page()
        assert raster.binarize_mixed(page, [box]).mode == "1"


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
