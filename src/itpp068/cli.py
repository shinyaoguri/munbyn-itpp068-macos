"""``itpp068`` コマンドライン。

標準ライブラリの argparse だけで構成し、追加の依存を持たない。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from PIL import Image

from . import __version__, code, device, fonts, pdf, raster
from . import text as text_module
from .errors import ITPP068Error
from .printer import Printer
from .raster import PRINT_WIDTH_DOTS
from .text import TextStyle

_ALIGNS = ("left", "center", "right")


def _read_text_argument(value: str) -> str:
    """``-`` なら標準入力から読む。"""
    if value == "-":
        return sys.stdin.read()
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="itpp068",
        description="MUNBYN ITPP068 サーマルレシートプリンタを操作する",
    )
    parser.add_argument("--version", action="version", version=f"itpp068 {__version__}")
    parser.add_argument(
        "--serial", help="USB デバイスのシリアル番号を指定して 1 台に絞る"
    )
    parser.add_argument(
        "--cups-queue",
        help="USB ではなく指定した CUPS の raw キューへ送る",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=PRINT_WIDTH_DOTS,
        metavar="DOTS",
        help=f"印字幅 (ドット)。80mm なら 576、58mm なら 384 (既定: {PRINT_WIDTH_DOTS})",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("devices", help="接続されているプリンタと利用可能なフォントを表示する")
    subparsers.add_parser("status", help="用紙・カバー・エラーの状態を表示する")

    def add_finishing(sub: argparse.ArgumentParser) -> None:
        """印字コマンド共通の仕上げオプション。"""
        sub.add_argument(
            "--feed", type=int, default=0, metavar="LINES", help="印字後に送る行数"
        )
        sub.add_argument("--cut", action="store_true", help="印字後に用紙をカットする")

    text_parser = subparsers.add_parser("text", help="テキストを印字する (日本語可)")
    text_parser.add_argument("text", help="印字する文字列。'-' で標準入力から読む")
    text_parser.add_argument("--scale", type=int, default=1, help="倍率 (1..8, 既定: 1)")
    text_parser.add_argument("--font-size", type=int, default=24, help="字面サイズ (px, 既定: 24)")
    text_parser.add_argument(
        "--font",
        metavar="PATH[:INDEX]",
        help="使うフォントファイル。TTC はフェイス番号を :N で指定できる",
    )
    text_parser.add_argument("--bold", action="store_true", help="太字にする")
    text_parser.add_argument("--underline", action="store_true", help="下線を引く")
    text_parser.add_argument("--invert", action="store_true", help="黒地に白抜きにする")
    text_parser.add_argument("--align", choices=_ALIGNS, default="left", help="揃え位置")
    text_parser.add_argument(
        "--line-spacing", type=float, default=1.25, help="行送りの倍率 (既定: 1.25)"
    )
    add_finishing(text_parser)

    qr_parser = subparsers.add_parser("qr", help="QR コードを印字する")
    qr_parser.add_argument("data", help="埋め込む内容。'-' で標準入力から読む")
    qr_parser.add_argument("--size", type=int, default=8, help="モジュールサイズ (1..16, 既定: 8)")
    qr_parser.add_argument(
        "--ec", choices=("L", "M", "Q", "H"), default="M", help="誤り訂正レベル (既定: M)"
    )
    qr_parser.add_argument("--align", choices=_ALIGNS, default="center", help="揃え位置")
    add_finishing(qr_parser)

    barcode_parser = subparsers.add_parser("barcode", help="1 次元バーコードを印字する")
    barcode_parser.add_argument("data", help="バーコードの内容")
    barcode_parser.add_argument(
        "--type",
        dest="kind",
        default="code128",
        choices=code.BARCODE_KINDS,
        help="バーコードの種別 (既定: code128)",
    )
    barcode_parser.add_argument("--height", type=int, default=80, help="高さ (ドット, 既定: 80)")
    barcode_parser.add_argument(
        "--module-width", type=int, default=3, help="細バーの幅 (2..6, 既定: 3)"
    )
    barcode_parser.add_argument(
        "--hri",
        choices=code.HRI_POSITIONS,
        default="below",
        help="人間可読文字の位置 (既定: below)",
    )
    barcode_parser.add_argument("--align", choices=_ALIGNS, default="center", help="揃え位置")
    add_finishing(barcode_parser)

    image_parser = subparsers.add_parser("image", help="画像を印字する")
    image_parser.add_argument("path", type=Path, help="画像ファイル")
    image_parser.add_argument(
        "--dither",
        choices=raster.DITHER_METHODS,
        default="atkinson",
        help="二値化の方式 (既定: atkinson)",
    )
    image_parser.add_argument(
        "--no-dither",
        dest="dither",
        action="store_const",
        const="none",
        help="ディザをやめて単純二値化する (線画・ロゴ向け)",
    )
    image_parser.add_argument(
        "--gamma", type=float, default=1.0, help="二値化前のガンマ補正 (既定: 1.0)"
    )
    image_parser.add_argument(
        "--sharpen", type=float, default=0.0, help="二値化前のシャープ強度 (既定: 0)"
    )
    image_parser.add_argument(
        "--threshold", type=int, default=128, help="二値化しきい値 (0..255, 既定: 128)"
    )
    image_parser.add_argument("--invert", action="store_true", help="白黒を反転する")
    image_parser.add_argument("--align", choices=_ALIGNS, default="center", help="揃え位置")
    add_finishing(image_parser)

    print_parser = subparsers.add_parser(
        "print",
        help="ファイルの種類を判別してそのまま印字する (PDF / 画像 / テキスト)",
        description=(
            "PDF・画像・テキストを判別して印字する。"
            "既定で印字後にカットする (--no-cut で抑止)。"
        ),
    )
    print_parser.add_argument("path", type=Path, help="印字するファイル")
    print_parser.add_argument(
        "--pages", metavar="SPEC", help="PDF のページ指定 (例: 1-3,5)"
    )
    print_parser.add_argument(
        "--rotate",
        type=int,
        choices=(0, 90, 180, 270),
        default=0,
        help="PDF の回転角。横長の資料は 90 にすると大きく印字できる",
    )
    print_parser.add_argument("--password", help="暗号化された PDF のパスワード")
    dither_group = print_parser.add_mutually_exclusive_group()
    dither_group.add_argument(
        "--dither",
        dest="dither",
        choices=raster.DITHER_METHODS,
        default=None,
        help="ページ全体をこの方式で二値化する (省略時、PDF は文字と画像で使い分ける)",
    )
    dither_group.add_argument(
        "--no-dither",
        dest="dither",
        action="store_const",
        const="none",
        help="ページ全体を単純二値化する",
    )
    print_parser.add_argument(
        "--threshold",
        type=int,
        help="二値化しきい値。文字が消えるなら上げる (PDF 既定 190 / 画像既定 128)",
    )
    print_parser.add_argument(
        "--photo-dither",
        choices=raster.DITHER_METHODS,
        default="atkinson",
        help="画像に使う二値化方式 (既定: atkinson)",
    )
    print_parser.add_argument(
        "--photo-gamma",
        type=float,
        default=1.8,
        help="画像のガンマ。大きいほど明るい (既定: 1.8)",
    )
    print_parser.add_argument(
        "--photo-sharpen", type=float, default=0.8, help="画像の輪郭強調 (既定: 0.8)"
    )
    print_parser.add_argument(
        "--no-trim",
        dest="trim",
        action="store_false",
        help="PDF の余白を切り詰めず、ページ全体を紙幅に収める",
    )
    print_parser.add_argument(
        "--margin",
        dest="margin_dots",
        type=int,
        default=0,
        metavar="DOTS",
        help="余白を切り詰めたあとに残す余白 (ドット, 既定: 0)",
    )
    print_parser.add_argument(
        "--font-size", type=int, help="テキストファイルの字面サイズ (px)"
    )
    print_parser.add_argument(
        "--align", choices=_ALIGNS, default="center", help="画像の揃え位置"
    )
    print_parser.add_argument(
        "--feed", type=int, default=3, metavar="LINES", help="印字後に送る行数 (既定: 3)"
    )
    print_parser.add_argument(
        "--no-cut", dest="cut", action="store_false", help="印字後にカットしない"
    )

    feed_parser = subparsers.add_parser("feed", help="紙送りする")
    feed_parser.add_argument("lines", type=int, nargs="?", default=1, help="送る行数 (既定: 1)")

    cut_parser = subparsers.add_parser("cut", help="用紙をカットする")
    cut_parser.add_argument(
        "--mode", choices=("partial", "full"), default="partial", help="カット方式"
    )

    drawer_parser = subparsers.add_parser("drawer", help="キャッシュドロアを開く")
    drawer_parser.add_argument("--pin", type=int, choices=(2, 5), default=2, help="ピン番号")

    raw_parser = subparsers.add_parser("raw", help="標準入力のバイト列をそのまま送る")
    raw_parser.add_argument(
        "--file", type=Path, help="標準入力の代わりに読み込むファイル"
    )

    subparsers.add_parser("selftest", help="全機能を使ったテストページを印字する")

    preview_parser = subparsers.add_parser(
        "preview", help="印字せず、組版結果を画像ファイルに書き出す"
    )
    preview_parser.add_argument(
        "kind", choices=("text", "image", "pdf"), help="プレビューする対象"
    )
    preview_parser.add_argument(
        "value", help="テキスト本文、または画像 / PDF ファイルのパス"
    )
    preview_parser.add_argument(
        "--pages", metavar="SPEC", help="PDF のページ指定 (例: 1-3,5)"
    )
    preview_parser.add_argument(
        "--rotate", type=int, choices=(0, 90, 180, 270), default=0, help="PDF の回転角"
    )
    preview_parser.add_argument("--threshold", type=int, help="二値化しきい値")
    preview_parser.add_argument(
        "--no-trim", dest="trim", action="store_false", help="PDF の余白を切り詰めない"
    )
    preview_parser.add_argument(
        "--margin", dest="margin_dots", type=int, default=0, metavar="DOTS",
        help="切り詰めたあとに残す余白 (ドット)",
    )
    preview_parser.add_argument(
        "-o", "--out", type=Path, default=Path("preview.png"), help="出力先 (既定: preview.png)"
    )
    preview_parser.add_argument("--scale", type=int, default=1, help="倍率 (1..8)")
    preview_parser.add_argument("--font-size", type=int, default=24, help="字面サイズ (px)")
    preview_parser.add_argument(
        "--font", metavar="PATH[:INDEX]", help="使うフォントファイル"
    )
    preview_parser.add_argument("--bold", action="store_true", help="太字にする")
    preview_parser.add_argument("--underline", action="store_true", help="下線を引く")
    preview_parser.add_argument("--invert", action="store_true", help="白黒を反転する")
    preview_parser.add_argument("--align", choices=_ALIGNS, default="left", help="揃え位置")
    preview_parser.add_argument(
        "--no-dither", dest="dither", action="store_false", help="誤差拡散をやめる"
    )

    return parser


def _open_printer(args: argparse.Namespace) -> Printer:
    return Printer.open(
        serial=args.serial, cups_queue=args.cups_queue, width_dots=args.width
    )


def _finish(printer: Printer, args: argparse.Namespace) -> None:
    """``--feed`` と ``--cut`` を適用する。"""
    if getattr(args, "feed", 0):
        printer.feed(args.feed)
    if getattr(args, "cut", False):
        printer.cut()


def _cmd_devices(args: argparse.Namespace) -> int:
    printers = device.find_devices(serial=args.serial)
    print("USB プリンタ:")
    if printers:
        for info in printers:
            mark = "*" if info.is_known_itpp068 else " "
            print(f"  {mark} {info.describe()}")
    else:
        print("  (見つかりません)")

    print("\nCUPS が認識している USB デバイス:", flush=True)
    cups = device.cups_devices()  # lpinfo はネットワーク探索を伴い十数秒かかる
    if cups:
        for entry in cups:
            print(f"    {entry.uri}")
            if entry.device_id:
                print(f"      device-id: {entry.device_id}")
    else:
        print("  (見つかりません。lpinfo が応答しなかった可能性もあります)")

    queues = device.cups_queues()
    print("\nCUPS のプリントキュー:")
    if queues:
        for queue in queues:
            mark = "*" if queue.looks_like_receipt_printer else " "
            print(f"  {mark} {queue.name}: {queue.uri}")
    else:
        print("  (登録されていません)")

    print("\n利用できる日本語フォント:")
    found = fonts.available_fonts()
    if found:
        for spec in found:
            print(f"    {spec.path} (index={spec.index})")
    else:
        print("  (見つかりません。環境変数 ITPP068_FONT で指定してください)")

    print("\n* 印は本ライブラリが対象と判断したものです。")
    return 0 if printers or queues else 1


def _cmd_status(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        state = printer.status()
    print(state.describe())
    print(f"  オンライン        : {'はい' if state.online else 'いいえ'}")
    print(f"  カバー            : {'開' if state.cover_open else '閉'}")
    print(f"  用紙              : {'あり' if state.paper_present else 'なし'}")
    print(f"  用紙残量わずか    : {'はい' if state.paper_near_end else 'いいえ'}")
    print(f"  カッターエラー    : {'あり' if state.cutter_error else 'なし'}")
    print(f"  復帰不能エラー    : {'あり' if state.unrecoverable_error else 'なし'}")
    print(f"  自動復帰エラー    : {'あり' if state.recoverable_error else 'なし'}")
    print(f"  ドロアピン3 HIGH  : {'はい' if state.drawer_kick_pin_high else 'いいえ'}")
    raw = " ".join(f"{k}=0x{v:02x}" for k, v in sorted(state.raw.items()))
    print(f"  生ステータス      : {raw}")
    return 0 if state.ready else 2


def _cmd_text(args: argparse.Namespace) -> int:
    body = _read_text_argument(args.text)
    with _open_printer(args) as printer:
        printer.text(
            body,
            scale=args.scale,
            font_size=args.font_size,
            bold=args.bold,
            underline=args.underline,
            invert=args.invert,
            align=args.align,
            line_spacing=args.line_spacing,
            font=args.font,
        )
        _finish(printer, args)
    return 0


def _cmd_qr(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        printer.qr(
            _read_text_argument(args.data),
            size=args.size,
            error_correction=args.ec,
            align=args.align,
        )
        _finish(printer, args)
    return 0


def _cmd_barcode(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        printer.barcode(
            args.data,
            kind=args.kind,
            height=args.height,
            module_width=args.module_width,
            hri=args.hri,
            align=args.align,
        )
        _finish(printer, args)
    return 0


def _cmd_image(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        printer.image(
            args.path,
            dither=args.dither,
            threshold=args.threshold,
            gamma=args.gamma,
            sharpen=args.sharpen,
            invert=args.invert,
            align=args.align,
        )
        _finish(printer, args)
    return 0


def _cmd_print(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        printer.print_file(
            args.path,
            pages=args.pages,
            dither=args.dither,
            threshold=args.threshold,
            align=args.align,
            font_size=args.font_size,
            rotation=args.rotate,
            password=args.password,
            photo_dither=args.photo_dither,
            photo_gamma=args.photo_gamma,
            photo_sharpen=args.photo_sharpen,
            trim=args.trim,
            margin_dots=args.margin_dots,
        )
        if args.feed:
            printer.feed(args.feed)
        if args.cut:
            printer.cut()
    return 0


def _cmd_feed(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        printer.feed(args.lines)
    return 0


def _cmd_cut(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        printer.cut(args.mode)
    return 0


def _cmd_drawer(args: argparse.Namespace) -> int:
    with _open_printer(args) as printer:
        printer.cash_drawer(args.pin)
    return 0


def _cmd_raw(args: argparse.Namespace) -> int:
    payload = args.file.read_bytes() if args.file else sys.stdin.buffer.read()
    if not payload:
        print("送信するデータがありません。", file=sys.stderr)
        return 1
    with _open_printer(args) as printer:
        printer.raw(payload)
    return 0


def _cmd_selftest(args: argparse.Namespace) -> int:
    sample = (
        "日本語の折り返しと禁則処理を確認するための文章です。"
        "行頭に句読点（、。）や閉じ括弧が来ないこと、"
        "URL https://example.com/path?query=1 が途中で切れないことを見てください。"
    )
    with _open_printer(args) as printer:
        printer.text("ITPP068 セルフテスト", scale=2, bold=True, align="center")
        printer.rule()
        printer.text("左揃え", align="left")
        printer.text("中央揃え", align="center")
        printer.text("右揃え", align="right")
        printer.rule(thickness=1)
        printer.text("太字と下線", bold=True, underline=True)
        printer.text("白抜き見出し", invert=True, align="center")
        printer.rule(thickness=1)
        printer.text(sample)
        printer.rule()
        printer.text("QR コード (UTF-8 で日本語も可)", align="center")
        printer.qr("https://example.com/ﾃｽﾄ 日本語データ")
        printer.text("JAN13 バーコード", align="center")
        printer.barcode("491234567890", kind="jan13")
        printer.text("CODE128 バーコード", align="center")
        printer.barcode("ITPP068-OK", kind="code128")
        printer.rule()
        printer.text(f"印字幅 {args.width} ドット / セルフテスト終了", align="center")
        printer.feed(3)
        printer.cut()
    return 0


def _preview_pdf(args: argparse.Namespace) -> Image.Image:
    """PDF の全ページを縦に連結した 1 枚の画像にする (印字される順に並ぶ)。"""
    selected = (
        pdf.parse_pages(args.pages, pdf.page_count(args.value)) if args.pages else None
    )
    rendered = [
        raster.prepare_image(
            page,
            max_width=args.width,
            dither=args.dither,
            invert=args.invert,
            canvas_width=args.width,
            threshold=pdf.DEFAULT_THRESHOLD if args.threshold is None else args.threshold,
        )
        for page in pdf.render_pages(
            args.value,
            width=args.width,
            pages=selected,
            rotation=args.rotate,
            trim=args.trim,
            margin_dots=args.margin_dots,
        )
    ]
    gap = pdf.DEFAULT_PAGE_GAP_DOTS
    height = sum(page.height for page in rendered) + gap * (len(rendered) - 1)
    sheet = Image.new("1", (args.width, height), 1)
    top = 0
    for page in rendered:
        sheet.paste(page, (0, top))
        top += page.height + gap
    return sheet


def _cmd_preview(args: argparse.Namespace) -> int:
    if args.kind == "text":
        style = TextStyle(
            font_size=args.font_size,
            scale=args.scale,
            bold=args.bold,
            underline=args.underline,
            invert=args.invert,
            align=args.align,
            font=fonts.font_spec(args.font) if args.font else None,
        )
        image = text_module.render_text(
            _read_text_argument(args.value), width=args.width, style=style
        )
    elif args.kind == "pdf":
        image = _preview_pdf(args)
    else:
        image = raster.prepare_image(
            args.value,
            max_width=args.width,
            dither=args.dither,
            invert=args.invert,
            canvas_width=args.width,
            align=args.align,
            **({} if args.threshold is None else {"threshold": args.threshold}),
        )
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        image.save(args.out)
    except (OSError, ValueError) as exc:
        # 拡張子が無いと Pillow が形式を判断できない。素の例外ではなく理由を示す。
        print(f"{args.out} に書き出せません: {exc}", file=sys.stderr)
        return 1
    print(f"{args.out} に書き出しました ({image.width}x{image.height})")
    return 0


_COMMANDS = {
    "devices": _cmd_devices,
    "status": _cmd_status,
    "text": _cmd_text,
    "qr": _cmd_qr,
    "barcode": _cmd_barcode,
    "image": _cmd_image,
    "print": _cmd_print,
    "feed": _cmd_feed,
    "cut": _cmd_cut,
    "drawer": _cmd_drawer,
    "raw": _cmd_raw,
    "selftest": _cmd_selftest,
    "preview": _cmd_preview,
}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI のエントリポイント。"""
    args = _build_parser().parse_args(argv)
    try:
        return _COMMANDS[args.command](args)
    except ITPP068Error as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # pragma: no cover
        print("中断しました。", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
