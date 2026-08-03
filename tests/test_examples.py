"""README が「細かいデザインの基本形」として示す例が動くことを確かめる。

examples/receipt.py の ``row`` は、日本語の比例フォントでは空白を詰めても桁が
揃わないという問題への回答として README から参照されている。壊れると README の
記述が嘘になるため、ここで守る。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

from itpp068 import FakeTransport, Printer
from itpp068.raster import PRINT_WIDTH_DOTS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

receipt = pytest.importorskip("receipt")


def dark_columns(image: Image.Image) -> list[int]:
    """暗い画素を含む列の番号。"""
    return [
        x
        for x in range(image.width)
        if any(image.getpixel((x, y)) < 128 for y in range(image.height))
    ]


def widest_gap(image: Image.Image) -> int:
    """最初と最後の文字の間にある、最も広い空白の幅 (ピクセル)。

    左右の文字がぶつかっていないかを測る。字間の隙間は 24px の日本語で
    高々 6px 程度なので、それより明らかに広ければ分離できている。
    """
    dark = set(dark_columns(image))
    if not dark:
        return image.width
    run = best = 0
    for x in range(min(dark), max(dark) + 1):
        run = 0 if x in dark else run + 1
        best = max(best, run)
    return best


class TestRow:
    def test_content_reaches_both_edges(self) -> None:
        # 左端と右端の双方に文字が届いていること。空白での桁揃えでは右端に届かない。
        columns = dark_columns(receipt.row("商品名 x2", "￥960"))
        assert min(columns) < 8
        assert max(columns) > PRINT_WIDTH_DOTS - 8

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("小計", "￥1,640"),
            ("ブレンドコーヒー x2", "￥960"),
            ("消費税 (10%)", "￥164"),
        ],
    )
    def test_right_edge_is_consistent(self, left: str, right: str) -> None:
        # 内容が変わっても右端の位置がぶれないこと (これが桁揃えの本質)。
        assert max(dark_columns(receipt.row(left, right))) > PRINT_WIDTH_DOTS - 8

    def test_long_left_side_is_truncated_so_the_price_stays_readable(self) -> None:
        # 切り詰めないと商品名が金額に重なって読めなくなる。
        # 切り詰めが効いていれば両者の間に明確な空白ができる。
        image = receipt.row("非常に長い商品名を並べて右側とぶつけるための文字列 x99", "￥12,345")
        assert image.width == PRINT_WIDTH_DOTS
        assert max(dark_columns(image)) > PRINT_WIDTH_DOTS - 8
        assert widest_gap(image) >= 16, "商品名と金額が接触しています"

    def test_short_left_side_is_not_truncated(self) -> None:
        # 収まる場合まで削ってしまわないこと。
        assert widest_gap(receipt.row("小計", "￥1,640")) > 200

    def test_respects_a_narrower_paper_width(self) -> None:
        image = receipt.row("小計", "￥1,640", width=384)
        assert image.width == 384
        assert max(dark_columns(image)) > 384 - 8

    def test_bold_and_larger_font_still_align(self) -> None:
        image = receipt.row("合計", "￥1,738", font_size=40, bold=True)
        assert max(dark_columns(image)) > PRINT_WIDTH_DOTS - 8


def test_build_produces_a_complete_job() -> None:
    fake = FakeTransport()
    receipt.build(Printer(fake))
    assert fake.data.startswith(b"\x1d\x76\x30\x00")  # 最初はラスタ画像
    assert b"\x1d\x28\x6b\x03\x00\x31\x51\x30" in fake.data  # QR の印字
    assert fake.data.endswith(b"\x1d\x56\x42\x28")  # 最後はカット


def test_build_respects_the_printer_width() -> None:
    fake = FakeTransport()
    receipt.build(Printer(fake, width_dots=384))
    assert fake.data[4:6] == b"\x30\x00"  # 384 / 8 = 48 バイト/行
