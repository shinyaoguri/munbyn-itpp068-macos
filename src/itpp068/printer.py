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

from pathlib import Path
from types import TracebackType
from typing import Literal, Self

from . import code, commands, raster
from . import status as status_module
from .code import BarcodeKind, HriPosition, QRErrorCorrection, QRModel
from .fonts import FontSpec, font_spec
from .raster import PRINT_WIDTH_DOTS, ImageSource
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
        dither: bool = True,
        threshold: int = 128,
        invert: bool = False,
        max_width: int | None = None,
    ) -> Self:
        """画像を印字する。

        Args:
            source: Pillow の画像、または画像ファイルのパス。
            align: 印字幅の中での配置。
            dither: ``True`` なら Floyd-Steinberg 誤差拡散 (写真向け)。
                ``False`` なら単純二値化 (線画・文字・ロゴ向け)。
            threshold: ``dither=False`` のときの二値化しきい値 (0..255)。
            invert: 白黒を反転する。
            max_width: 縮小先の最大幅。省略時は ``width_dots``。
        """
        bitmap = raster.prepare_image(
            source,
            max_width=max_width if max_width is not None else self.width_dots,
            dither=dither,
            threshold=threshold,
            invert=invert,
            canvas_width=self.width_dots,
            align=align,
        )
        for chunk in raster.raster_commands(bitmap):
            self.raw(chunk)
        return self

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
