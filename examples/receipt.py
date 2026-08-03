#!/usr/bin/env python3
"""レシート風の伝票を印字する例。

    python examples/receipt.py            # 実際に印字する
    python examples/receipt.py --preview  # 印字せず preview.png に書き出す

「商品名は左、金額は右」のように 1 行の中で左右に振り分ける組版は、本ライブラリの
`Printer.text` だけでは書けない。日本語フォントは比例フォントで、半角スペースの幅
(24px 指定で約 8px) が英数字の幅 (約 16〜18px) と一致しないため、空白を詰めても
右端は揃わない。

そこで Pillow で 1 行ぶんの画像を自分で組み、`Printer.image` で送る。これが本
ライブラリで細かいレイアウトを行うときの基本形になる。
"""

from __future__ import annotations

import argparse
from datetime import datetime

from PIL import Image, ImageDraw

from itpp068 import FakeTransport, Printer
from itpp068.fonts import load_font
from itpp068.raster import PRINT_WIDTH_DOTS

ITEMS: list[tuple[str, int, int]] = [
    ("ブレンドコーヒー", 2, 480),
    ("チーズケーキ", 1, 620),
    ("たまごサンド", 1, 540),
]


def row(
    left: str,
    right: str,
    *,
    width: int = PRINT_WIDTH_DOTS,
    font_size: int = 24,
    bold: bool = False,
    line_spacing: float = 1.25,
) -> Image.Image:
    """左端と右端に文字を配置した 1 行ぶんの画像を作る。

    左側が長くて右側とぶつかる場合は、左側を省略記号付きで詰める
    (金額は必ず読めるようにする)。
    """
    font = load_font(font_size, bold=bold)
    ascent, descent = font.getmetrics()
    height = max(1, round((ascent + descent) * line_spacing))

    available = width - font.getlength(right) - font.getlength("  ")
    if font.getlength(left) > available:
        while left and font.getlength(left + "…") > available:
            left = left[:-1]
        left += "…"

    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    baseline = (height - (ascent + descent)) // 2
    draw.text((0, baseline), left, font=font, fill=0, anchor="la")
    draw.text((width, baseline), right, font=font, fill=0, anchor="ra")
    return image


def build(printer: Printer) -> None:
    """伝票 1 枚ぶんの内容を組み立てる。"""
    subtotal = sum(price * count for _, count, price in ITEMS)
    tax = round(subtotal * 0.10)
    total = subtotal + tax
    width = printer.width_dots

    printer.text("サンプル珈琲店", scale=2, bold=True, align="center")
    printer.text("東京都千代田区1-1-1 / TEL 03-0000-0000", align="center", font_size=18)
    printer.feed_dots(8)
    printer.rule()

    printer.image(row("領収書", datetime.now().strftime("%Y/%m/%d %H:%M"), width=width))
    printer.feed_dots(8)

    for name, count, price in ITEMS:
        printer.image(row(f"{name} x{count}", f"￥{price * count:,}", width=width))

    printer.rule(thickness=1)
    printer.image(row("小計", f"￥{subtotal:,}", width=width))
    printer.image(row("消費税 (10%)", f"￥{tax:,}", width=width))
    printer.rule(thickness=1)
    printer.image(row("合計", f"￥{total:,}", width=width, font_size=40, bold=True))

    printer.feed_dots(16)
    printer.text("またのご来店をお待ちしております", align="center", font_size=18)
    printer.feed_dots(8)

    printer.qr(f"https://example.com/receipt?total={total}", size=6)
    printer.text("上記 QR から明細をご覧いただけます", align="center", font_size=18)

    printer.feed(3)
    printer.cut()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preview",
        action="store_true",
        help="印字せず、送信バイト数と明細行の組版結果 (preview.png) を確認する",
    )
    args = parser.parse_args()

    if args.preview:
        fake = FakeTransport()
        build(Printer(fake))
        print(f"送信バイト数: {len(fake.data):,}")

        rows = [row(f"{n} x{c}", f"￥{p * c:,}") for n, c, p in ITEMS]
        sheet = Image.new("L", (PRINT_WIDTH_DOTS, sum(r.height for r in rows)), 255)
        y = 0
        for rendered in rows:
            sheet.paste(rendered, (0, y))
            y += rendered.height
        sheet.save("preview.png")
        print("preview.png に明細行の組版結果を書き出しました")
        return

    with Printer.open() as printer:
        state = printer.status()
        if not state.ready:
            raise SystemExit(f"印字できません: {state.describe()}")
        build(printer)


if __name__ == "__main__":
    main()
