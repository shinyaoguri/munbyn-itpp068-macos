"""高レベルの印字 API。

典型的な使い方::

    from itpp068 import Printer

    with Printer.open() as p:
        p.text("ご来店ありがとうございます", scale=2, bold=True, align="center")
        p.rule()
        p.qr("https://example.com")
        p.feed(2)
        p.cut()

``with`` を抜けるときに送信済みバイトをフラッシュしてトランスポートを閉じるが、
紙送りやカットは自動では行わない (意図しない紙の消費を避けるため)。
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from types import TracebackType
from typing import Literal, Self

from PIL import Image

from . import code, commands, documents, raster
from . import pdf as pdf_module
from . import status as status_module
from .code import BarcodeKind, HriPosition, QRErrorCorrection, QRModel
from .fonts import FontSpec, font_spec
from .raster import PRINT_WIDTH_DOTS, DitherSpec, ImageSource
from .status import PrinterStatus
from .text import Align, TextStyle, render_text
from .transport import Transport, open_transport


class Printer:
    """ITPP068 への印字を担う高レベルオブジェクト。

    テキストと画像は 576 ドット幅のキャンバスへ配置してからラスタ画像として送るため、
    揃え位置はプリンタ側の設定に依存せず決まる。QR・バーコードはプリンタが
    シンボルを生成するので、こちらは ``ESC a`` による揃え指定を使う。
    """

    def __init__(
        self,
        transport: Transport,
        *,
        width_dots: int = PRINT_WIDTH_DOTS,
        default_font_size: int = 24,
    ) -> None:
        """
        Args:
            transport: 送信先のトランスポート。
            width_dots: 1 行の印字幅 (ドット)。80mm 用紙なら 576、58mm なら 384。
            default_font_size: ``text`` の既定の字面サイズ (ピクセル)。

        Note:
            コンストラクタは一切通信しない。既知の状態から始めたい場合は
            :meth:`Printer.open` を使うか、明示的に :meth:`reset` を呼ぶ。
        """
        if width_dots <= 0:
            raise ValueError(f"width_dots は 1 以上でなければなりません: {width_dots}")
        self.transport = transport
        self.width_dots = width_dots
        self.default_font_size = default_font_size

    @classmethod
    def open(
        cls,
        *,
        serial: str | None = None,
        cups_queue: str | None = None,
        width_dots: int = PRINT_WIDTH_DOTS,
        default_font_size: int = 24,
        timeout_ms: int = 10_000,
        initialize: bool = True,
    ) -> Self:
        """トランスポートを自動選択してプリンタを開く。

        Args:
            serial: USB デバイスのシリアル番号で 1 台に絞る。
            cups_queue: 指定すると USB を試さず CUPS の raw キューを使う。
            width_dots: 1 行の印字幅 (ドット)。
            default_font_size: ``text`` の既定の字面サイズ (ピクセル)。
            timeout_ms: USB 転送のタイムアウト (ミリ秒)。
            initialize: ``True`` なら ``ESC @`` を送って既知の状態から始める。
        """
        transport = open_transport(
            serial=serial, cups_queue=cups_queue, timeout_ms=timeout_ms
        )
        printer = cls(
            transport, width_dots=width_dots, default_font_size=default_font_size
        )
        if initialize:
            printer.reset()
        return printer

    # --- 基本操作 ---------------------------------------------------------

    def raw(self, data: bytes) -> Self:
        """任意のバイト列をそのまま送る。"""
        self.transport.write(data)
        return self

    def reset(self) -> Self:
        """``ESC @`` — プリンタを初期化する。"""
        return self.raw(commands.initialize())

    def flush(self) -> Self:
        """バッファされているデータを送出する。"""
        self.transport.flush()
        return self

    def close(self) -> None:
        """送出してからトランスポートを閉じる。"""
        try:
            self.transport.flush()
        finally:
            self.transport.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc is not None:
            self.transport.close()
            return
        self.close()

    # --- 内容 -------------------------------------------------------------

    def text(
        self,
        text: str,
        *,
        scale: int = 1,
        bold: bool = False,
        align: Align = "left",
        underline: bool = False,
        invert: bool = False,
        font_size: int | None = None,
        line_spacing: float = 1.25,
        font: FontSpec | str | Path | None = None,
        style: TextStyle | None = None,
    ) -> Self:
        """日本語を含む任意のテキストを印字する。

        テキストは Pillow で ``width_dots`` 幅のビットマップへ組版され、
        ラスタ画像として送られる。折り返しと禁則処理は自動で行われる。

        Args:
            text: 印字する文字列。``\\n`` は強制改行。
            scale: 倍率 (1..8)。``font_size * scale`` の大きさで描画する。
            bold: 太字にする。
            align: 揃え位置。
            underline: 下線を引く。
            invert: 黒地に白抜きにする。
            font_size: 字面サイズ (ピクセル)。省略時は ``default_font_size``。
            line_spacing: 行送りの倍率。
            font: 使うフォント。``"/path/to/font.ttf"`` や TTC のフェイスを選ぶ
                ``"/path/to/font.ttc:2"`` の形式でも指定できる。
            style: これを渡すと上記の個別指定は無視される。
        """
        resolved = style or TextStyle(
            font_size=font_size if font_size is not None else self.default_font_size,
            scale=scale,
            bold=bold,
            align=align,
            underline=underline,
            invert=invert,
            line_spacing=line_spacing,
            font=font_spec(font) if font is not None else None,
        )
        image = render_text(text, width=self.width_dots, style=resolved)
        # 組版済みの画像は階調を持たないため、誤差拡散をかけると輪郭が濁る。
        return self.image(image, dither=False, align="left")

    def image(
        self,
        source: ImageSource,
        *,
        align: Align = "center",
        dither: DitherSpec = "atkinson",
        threshold: int = 128,
        gamma: float = 1.0,
        sharpen: float = 0.0,
        invert: bool = False,
        max_width: int | None = None,
    ) -> Self:
        """画像を印字する。

        Args:
            source: Pillow の画像、または画像ファイルのパス。
            align: 印字幅の中での配置。
            dither: 二値化の方式。``atkinson`` (既定) / ``floyd-steinberg`` /
                ``bayer`` / ``none``。``True``/``False`` も受け付ける。
                線画・文字・ロゴは ``none`` が綺麗。
            threshold: ``none`` のときの二値化しきい値 (0..255)。
            gamma: 二値化前のガンマ補正。1 より大きくすると明るくなる。
                サーマルは暗く出るので、写真では 1.4〜1.8 が実用域。
            sharpen: 二値化前のアンシャープマスクの強さ。0 で無効。
            invert: 白黒を反転する。
            max_width: 縮小先の最大幅。省略時は ``width_dots``。
        """
        bitmap = raster.prepare_image(
            source,
            max_width=max_width if max_width is not None else self.width_dots,
            dither=dither,
            threshold=threshold,
            gamma=gamma,
            sharpen=sharpen,
            invert=invert,
            canvas_width=self.width_dots,
            align=align,
        )
        for chunk in raster.raster_commands(bitmap):
            self.raw(chunk)
        return self

    def pdf(
        self,
        source: pdf_module.PdfSource,
        *,
        pages: Sequence[int] | str | None = None,
        dither: DitherSpec | None = None,
        threshold: int = pdf_module.DEFAULT_THRESHOLD,
        photo_dither: DitherSpec = "atkinson",
        photo_gamma: float = 1.8,
        photo_sharpen: float = 0.8,
        supersample: int = pdf_module.DEFAULT_SUPERSAMPLE,
        rotation: int = 0,
        page_gap_dots: int = pdf_module.DEFAULT_PAGE_GAP_DOTS,
        password: str | None = None,
        trim: bool = True,
        margin_dots: int = 0,
    ) -> Self:
        """PDF を各ページごとにラスタ画像として印字する。

        A4 の PDF を 80mm 幅へ収めると約 1/3 に縮む。縮小後の文字はアンチエイリアスで
        淡くなるため、文字はしきい値で切る必要がある。しかし同じ処理を写真にかけると
        真っ黒に潰れてしまう。

        そこで既定では、**PDF に埋め込まれた画像の位置を PDFium から取得し、その矩形
        だけディザをかけて、残りはしきい値で処理する**。位置は推測ではなく PDF が
        保持している実際の値なので、文字と写真の境目で取り違えることがない。

        ページ全体を同じ方式で処理したい場合は ``dither`` を明示する。

        Args:
            source: PDF のパス、またはバイト列。
            pages: 印字するページ。``[1, 3]`` のような番号 (1 始まり) か、
                ``"1-3,5"`` 形式の文字列。``None`` なら全ページ。
            dither: 指定するとページ全体をこの方式で二値化する。``None`` (既定) は
                領域別 (文字はしきい値、埋め込み画像は ``photo_dither``)。
            threshold: 文字部分のしきい値。文字が消えるなら上げる。
            photo_dither: 埋め込み画像に使う二値化方式。
            photo_gamma: 埋め込み画像に適用するガンマ。1 より大きいほど明るくなる。
            photo_sharpen: 埋め込み画像に適用するアンシャープマスクの強さ。

        Note:
            ``photo_*`` の既定値は、実機で 6 通りを刷り比べて選んだもの
            (Atkinson / ガンマ 1.8 / シャープ 0.8)。画面上より紙の上のほうが
            全体に暗く沈むため、ガンマは強めが良く出る。
            supersample: 内部描画の倍率。大きいほど綺麗だが遅い。
            rotation: 回転角 (0/90/180/270)。回転させると埋め込み画像の位置を
                特定できないため、領域別は効かずページ全体が同じ処理になる。
            page_gap_dots: ページ間に空ける余白 (ドット)。
            password: 暗号化された PDF のパスワード。

        Raises:
            PdfError: pypdfium2 が未導入、PDF を開けない、引数が不正な場合。
        """
        selected: Sequence[int] | None
        if isinstance(pages, str):
            selected = pdf_module.parse_pages(
                pages, pdf_module.page_count(source, password=password)
            )
        else:
            selected = pages

        rendered = pdf_module.render(
            source,
            width=self.width_dots,
            pages=selected,
            supersample=supersample,
            rotation=rotation,
            password=password,
            trim=trim,
            margin_dots=margin_dots,
        )
        for index, page in enumerate(rendered):
            if index and page_gap_dots:
                self.feed_dots(page_gap_dots)
            if dither is None:
                bitmap = raster.binarize_mixed(
                    page.image,
                    page.photo_boxes,
                    threshold=threshold,
                    photo_dither=photo_dither,
                    photo_gamma=photo_gamma,
                    photo_sharpen=photo_sharpen,
                )
                self._send_bitmap(bitmap)
            else:
                self.image(page.image, dither=dither, threshold=threshold, align="left")
        return self

    def _send_bitmap(self, bitmap: Image.Image) -> Self:
        """二値化済みの画像を、印字幅に合わせてそのまま送る。"""
        if bitmap.width % 8:
            padded = Image.new("1", (-(-bitmap.width // 8) * 8, bitmap.height), 1)
            padded.paste(bitmap, (0, 0))
            bitmap = padded
        for chunk in raster.raster_commands(bitmap):
            self.raw(chunk)
        return self

    def print_file(
        self,
        source: str | os.PathLike[str],
        *,
        pages: Sequence[int] | str | None = None,
        dither: DitherSpec | None = None,
        threshold: int | None = None,
        photo_dither: DitherSpec = "atkinson",
        photo_gamma: float = 1.8,
        photo_sharpen: float = 0.8,
        align: Align = "center",
        font_size: int | None = None,
        rotation: int = 0,
        password: str | None = None,
        trim: bool = True,
        margin_dots: int = 0,
    ) -> Self:
        """ファイルの種類を判別して、そのまま印字する。

        PDF・画像・テキストに対応する。種類ごとに適した既定値が選ばれるので、
        「とりあえずこのファイルを刷りたい」ときはこれを使う。

        Args:
            source: 印字するファイル。
            pages: PDF のページ指定。PDF 以外に指定するとエラーになる。
            dither: 二値化の方式。``None`` なら種類ごとの既定 (PDF は領域別 /
                画像は ``atkinson``)。
            threshold: 二値化のしきい値。``None`` なら種類ごとの既定
                (PDF は 190 / 画像は 128)。
            photo_dither: PDF に埋め込まれた画像の二値化方式。
            photo_gamma: PDF に埋め込まれた画像のガンマ。
            photo_sharpen: PDF に埋め込まれた画像のシャープ強度。
            align: 画像の揃え位置。
            font_size: テキストの字面サイズ。
            rotation: PDF の回転角。
            password: PDF のパスワード。
            trim: PDF の余白を切り詰めて紙幅いっぱいに広げる。
            margin_dots: 切り詰めたあとに残す余白 (ドット)。

        Raises:
            UnsupportedDocumentError: 印字方法を判別できないファイルの場合。
            ValueError: ファイルの種類に対して意味のない引数を指定した場合。
        """
        kind = documents.detect_kind(source)

        if kind == "pdf":
            return self.pdf(
                source,
                pages=pages,
                dither=dither,  # None なら領域別
                threshold=(
                    pdf_module.DEFAULT_THRESHOLD if threshold is None else threshold
                ),
                photo_dither=photo_dither,
                photo_gamma=photo_gamma,
                photo_sharpen=photo_sharpen,
                rotation=rotation,
                password=password,
                trim=trim,
                margin_dots=margin_dots,
            )

        if pages is not None:
            raise ValueError(f"pages は PDF にのみ指定できます (このファイルは {kind})")
        if rotation:
            raise ValueError(f"rotation は PDF にのみ指定できます (このファイルは {kind})")

        if kind == "image":
            # 写真を「とりあえず刷る」用途なので、PDF の埋め込み画像と同じ設定を使う。
            return self.image(
                source,
                align=align,
                dither="atkinson" if dither is None else dither,
                threshold=128 if threshold is None else threshold,
                gamma=photo_gamma,
                sharpen=photo_sharpen,
            )

        return self.text(
            documents.read_text(source),
            font_size=font_size if font_size is not None else self.default_font_size,
        )

    def rule(self, *, thickness: int = 2, margin: int = 0) -> Self:
        """区切りの横線を引く。

        Args:
            thickness: 線の太さ (ドット)。
            margin: 左右に空けるドット数。
        """
        width = self.width_dots - margin * 2
        if width <= 0:
            raise ValueError(
                f"margin が大きすぎます (印字幅 {self.width_dots} に対して {margin})。"
            )
        bar = raster.solid_bar(width, thickness)
        return self.image(bar, align="center", dither=False)

    def qr(
        self,
        data: str | bytes,
        *,
        size: int = 8,
        error_correction: QRErrorCorrection = "M",
        model: QRModel = 2,
        align: Align = "center",
        encoding: str = "utf-8",
    ) -> Self:
        """QR コードを印字する。

        日本語を含む内容も UTF-8 のまま埋め込める。

        Args:
            data: 埋め込む内容。
            size: 1 モジュールのドット数 (1..16)。
            error_correction: 誤り訂正レベル (L/M/Q/H)。
            model: QR のモデル (1 または 2)。
            align: 揃え位置。
            encoding: ``data`` が ``str`` のときの文字コード。
        """
        with self._justified(align):
            self.raw(
                code.qr_code(
                    data,
                    size=size,
                    error_correction=error_correction,
                    model=model,
                    encoding=encoding,
                )
            )
        return self

    def barcode(
        self,
        data: str,
        *,
        kind: BarcodeKind = "code128",
        height: int = 80,
        module_width: int = 3,
        hri: HriPosition = "below",
        hri_font_b: bool = False,
        align: Align = "center",
    ) -> Self:
        """1 次元バーコードを印字する。

        JAN13 などの固定長コードは、チェックディジットを省略すると自動計算する。

        Args:
            data: バーコードの内容。
            kind: 種別 (``jan13``/``code128``/``code39`` など)。
            height: 高さ (1..255 ドット)。
            module_width: 細バーの幅 (2..6 ドット)。
            hri: 人間可読文字の表示位置。
            hri_font_b: HRI に小さいフォント B を使う。
            align: 揃え位置。
        """
        with self._justified(align):
            self.raw(
                code.barcode(
                    data,
                    kind=kind,
                    height=height,
                    module_width=module_width,
                    hri=hri,
                    hri_font_b=hri_font_b,
                )
            )
        return self

    def pdf417(self, data: str | bytes, *, align: Align = "center", **options: int | bool) -> Self:
        """PDF417 を印字する。オプションは :func:`itpp068.code.pdf417` を参照。"""
        with self._justified(align):
            self.raw(code.pdf417(data, **options))  # type: ignore[arg-type]
        return self

    # --- 紙の制御 ---------------------------------------------------------

    def feed(self, lines: int = 1) -> Self:
        """``lines`` 行ぶん紙送りする。"""
        return self.raw(commands.feed_lines(lines))

    def feed_dots(self, dots: int) -> Self:
        """``dots`` ドットぶん紙送りする (203dpi なので 8 ドット ≒ 1mm)。"""
        return self.raw(commands.feed_dots(dots))

    def cut(self, mode: Literal["partial", "full"] = "partial", *, feed: int = 40) -> Self:
        """紙送りしてからカットする。

        Args:
            mode: ``partial`` は用紙を数ミリ残して切る (ITPP068 の標準)。
            feed: カット前に送るドット数。カッター位置まで印字部分を送るために必要。
        """
        return self.raw(commands.cut(mode, feed))

    def cash_drawer(self, pin: Literal[2, 5] = 2, *, on_ms: int = 100, off_ms: int = 100) -> Self:
        """キャッシュドロアを開くパルスを出す。"""
        return self.raw(commands.cash_drawer(pin, on_ms=on_ms, off_ms=off_ms))

    # --- 状態 -------------------------------------------------------------

    def status(self, *, timeout_ms: int = 2000) -> PrinterStatus:
        """プリンタの状態を問い合わせる (USB 接続時のみ)。

        Raises:
            NotBidirectionalError: CUPS raw など片方向のトランスポートの場合。
        """
        return status_module.query(self.transport, timeout_ms=timeout_ms)

    # --- 内部 -------------------------------------------------------------

    class _Justified:
        """``ESC a`` で揃えを設定し、抜けるときに左揃えへ戻すコンテキスト。"""

        def __init__(self, printer: Printer, align: Align) -> None:
            self._printer = printer
            self._align = align

        def __enter__(self) -> None:
            if self._align != "left":
                self._printer.raw(commands.justification(self._align))

        def __exit__(
            self,
            exc_type: type[BaseException] | None,
            exc: BaseException | None,
            tb: TracebackType | None,
        ) -> None:
            if self._align != "left" and exc is None:
                self._printer.raw(commands.justification("left"))

    def _justified(self, align: Align) -> Printer._Justified:
        return Printer._Justified(self, align)


# --- 1 行で済ませたいとき --------------------------------------------------
#
# 接続・紙送り・カット・後始末をまとめて行う。細かく制御したい場合は Printer を使う。


def print_file(
    source: str | os.PathLike[str],
    *,
    cut: bool = True,
    feed: int = 3,
    serial: str | None = None,
    cups_queue: str | None = None,
    width_dots: int = PRINT_WIDTH_DOTS,
    **options: object,
) -> None:
    """ファイルを 1 行で印字する。

        import itpp068
        itpp068.print_file("report.pdf")

    PDF・画像・テキストを種類に応じて印字し、紙送りしてカットする。
    ``options`` は :meth:`Printer.print_file` にそのまま渡る。
    """
    with Printer.open(
        serial=serial, cups_queue=cups_queue, width_dots=width_dots
    ) as printer:
        printer.print_file(source, **options)  # type: ignore[arg-type]
        if feed:
            printer.feed(feed)
        if cut:
            printer.cut()


def print_text(
    text: str,
    *,
    cut: bool = True,
    feed: int = 3,
    serial: str | None = None,
    cups_queue: str | None = None,
    width_dots: int = PRINT_WIDTH_DOTS,
    **options: object,
) -> None:
    """文字列を 1 行で印字する。

        import itpp068
        itpp068.print_text("こんにちは、世界")

    ``options`` は :meth:`Printer.text` にそのまま渡る。
    """
    with Printer.open(
        serial=serial, cups_queue=cups_queue, width_dots=width_dots
    ) as printer:
        printer.text(text, **options)  # type: ignore[arg-type]
        if feed:
            printer.feed(feed)
        if cut:
            printer.cut()
