#!/usr/bin/env python3
"""レシート風の伝票を印字する例。

    python examples/receipt.py            # 実際に印字する
    python examples/receipt.py --preview  # 印字せず preview.png に書き出す

金額の桁揃えのように「1 行の中で左右に配置する」組版は、本ライブラリが
標準では持っていない。ここでは全角/半角の文字幅を数えて空白で埋める例を示す。
"""

from __future__ import annotations

import argparse
import unicodedata
from datetime import datetime

from itpp068 import FakeTransport, Printer, TextStyle, render_text

#: 半角 1 文字を 1 とした 1 行の文字数。字面 24px・印字幅 576 ドットなら 48。
COLUMNS = 48

ITEMS: list[tuple[str, int, int]] = [
    ("ブレンドコーヒー", 2, 480),
    ("チーズケーキ", 1, 620),
    ("たまごサンド", 1, 540),
]


def display_width(text: str) -> int:
    """端末やモノスペース組版での見た目の幅 (半角を 1、全角を 2 として数える)。"""
    return sum(2 if unicodedata.east_asian_width(c) in "FWA" else 1 for c in text)


def justify(left: str, right: str, columns: int = COLUMNS) -> str:
    """左右に寄せた 1 行を作る。収まらない場合は左側を切り詰める。"""
    padding = columns - display_width(left) - display_width(right)
    if padding >= 1:
        return f"{left}{' ' * padding}{right}"
    # 溢れる場合は左側を削る (右側の金額は必ず見えるようにする)
    trimmed = left
    while trimmed and display_width(trimmed) + display_width(right) + 1 > columns:
        trimmed = trimmed[:-1]
    return f"{trimmed} {right}"


def build(printer: Printer) -> None:
    """伝票 1 枚ぶんの内容を組み立てる。"""
    subtotal = sum(price * count for _, count, price in ITEMS)
    tax = round(subtotal * 0.10)
    total = subtotal + tax

    printer.text("サンプル珈琲店", scale=2, bold=True, align="center")
    printer.text("東京都千代田区1-1-1 / TEL 03-0000-0000", align="center", font_size=18)
    printer.feed_dots(8)
    printer.rule()

    printer.text(datetime.now().strftime("%Y/%m/%d %H:%M"), align="left", font_size=20)
    printer.feed_dots(8)

    for name, count, price in ITEMS:
        printer.text(justify(f"{name} x{count}", f"￥{price * count:,}"))

    printer.rule(thickness=1)
    printer.text(justify("小計", f"￥{subtotal:,}"))
    printer.text(justify("消費税 (10%)", f"￥{tax:,}"))
    printer.rule(thickness=1)
    printer.text(justify("合計", f"￥{total:,}"), scale=2, bold=True)

    printer.feed_dots(16)
    printer.text("領収書の再発行はできません", align="center", font_size=18)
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
        help="印字せず、テキスト部分の組版結果を preview.png に書き出す",
    )
    args = parser.parse_args()

    if args.preview:
        # 実際の送信内容を確認しつつ、感熱紙は消費しない。
        fake = FakeTransport()
        build(Printer(fake))
        print(f"送信バイト数: {len(fake.data)}")

        lines = [justify(f"{n} x{c}", f"￥{p * c:,}") for n, c, p in ITEMS]
        render_text("\n".join(lines), style=TextStyle()).save("preview.png")
        print("preview.png に商品行の組版結果を書き出しました")
        return

    with Printer.open() as printer:
        state = printer.status()
        if not state.ready:
            raise SystemExit(f"印字できません: {state.describe()}")
        build(printer)


if __name__ == "__main__":
    main()
