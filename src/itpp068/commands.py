"""ESC/POS コマンドのバイト列ビルダ。

このモジュールは純粋関数だけで構成され、入出力を一切行わない。
そのため実機なしでバイト列を検証できる。

コマンドの詳細は ``docs/escpos-reference.md`` を参照。
"""

from __future__ import annotations

from typing import Literal

ESC = 0x1B
GS = 0x1D
FS = 0x1C
DLE = 0x10
EOT = 0x04
LF = 0x0A

Align = Literal["left", "center", "right"]
CutMode = Literal["partial", "full"]
Underline = Literal[0, 1, 2]

_ALIGN_VALUES: dict[str, int] = {"left": 0, "center": 1, "right": 2}
_CUT_VALUES: dict[str, int] = {"full": 65, "partial": 66}


def _u8(value: int, name: str) -> int:
    """0..255 に収まることを確認する。"""
    if not 0 <= value <= 255:
        raise ValueError(f"{name} は 0..255 の範囲でなければなりません: {value}")
    return value


def _u16le(value: int, name: str) -> bytes:
    """16 ビット値をリトルエンディアン 2 バイトにする。"""
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f"{name} は 0..65535 の範囲でなければなりません: {value}")
    return bytes([value & 0xFF, value >> 8])


def initialize() -> bytes:
    """``ESC @`` — プリンタを初期化する (印字バッファは保持されない)。"""
    return bytes([ESC, 0x40])


def justification(align: Align) -> bytes:
    """``ESC a n`` — 行の揃え位置を設定する。ラスタ画像にも適用される。"""
    if align not in _ALIGN_VALUES:
        raise ValueError(f"align は 'left'/'center'/'right' のいずれかです: {align!r}")
    return bytes([ESC, 0x61, _ALIGN_VALUES[align]])


def bold(enabled: bool) -> bytes:
    """``ESC E n`` — 強調 (太字) の有効/無効。"""
    return bytes([ESC, 0x45, int(enabled)])


def underline(mode: Underline) -> bytes:
    """``ESC - n`` — 下線 (0=なし, 1=1 ドット, 2=2 ドット)。"""
    if mode not in (0, 1, 2):
        raise ValueError(f"underline は 0/1/2 のいずれかです: {mode}")
    return bytes([ESC, 0x2D, mode])


def reverse(enabled: bool) -> bytes:
    """``GS B n`` — 白黒反転印字の有効/無効。"""
    return bytes([GS, 0x42, int(enabled)])


def char_size(width: int = 1, height: int = 1) -> bytes:
    """``GS ! n`` — 文字の横倍率/縦倍率 (それぞれ 1..8)。"""
    for label, value in (("width", width), ("height", height)):
        if not 1 <= value <= 8:
            raise ValueError(f"{label} は 1..8 の範囲でなければなりません: {value}")
    return bytes([GS, 0x21, ((width - 1) << 4) | (height - 1)])


def code_table(page: int) -> bytes:
    """``ESC t n`` — 文字コードテーブル (コードページ) を選択する。"""
    return bytes([ESC, 0x74, _u8(page, "page")])


def line_spacing(dots: int | None = None) -> bytes:
    """``ESC 3 n`` / ``ESC 2`` — 行送り量を設定する。``None`` で既定値に戻す。"""
    if dots is None:
        return bytes([ESC, 0x32])
    return bytes([ESC, 0x33, _u8(dots, "dots")])


def feed_lines(lines: int = 1) -> bytes:
    """``ESC d n`` — n 行ぶん紙送りする。"""
    return bytes([ESC, 0x64, _u8(lines, "lines")])


def feed_dots(dots: int) -> bytes:
    """``ESC J n`` — n ドットぶん紙送りする (203dpi なので 1 ドット ≒ 0.125mm)。"""
    return bytes([ESC, 0x4A, _u8(dots, "dots")])


def cut(mode: CutMode = "partial", feed: int = 0) -> bytes:
    """``GS V m n`` — n ドット紙送りしてからカットする。

    ITPP068 の標準はパーシャルカット (用紙を数ミリ残して切る)。
    """
    if mode not in _CUT_VALUES:
        raise ValueError(f"mode は 'partial'/'full' のいずれかです: {mode!r}")
    return bytes([GS, 0x56, _CUT_VALUES[mode], _u8(feed, "feed")])


def cash_drawer(pin: Literal[2, 5] = 2, on_ms: int = 100, off_ms: int = 100) -> bytes:
    """``ESC p m t1 t2`` — キャッシュドロアを開くパルスを出す。

    Args:
        pin: ドロアキックコネクタのピン (2 または 5)。
        on_ms: パルスの ON 時間 (ミリ秒)。2ms 単位に丸められる。
        off_ms: パルスの OFF 時間 (ミリ秒)。2ms 単位に丸められる。
    """
    if pin not in (2, 5):
        raise ValueError(f"pin は 2 または 5 です: {pin}")
    t1 = _u8(min(on_ms // 2, 255), "on_ms")
    t2 = _u8(min(off_ms // 2, 255), "off_ms")
    return bytes([ESC, 0x70, 0 if pin == 2 else 1, t1, t2])


def print_area_width(dots: int) -> bytes:
    """``GS W nL nH`` — 印字領域の幅をドット単位で設定する。"""
    return bytes([GS, 0x57]) + _u16le(dots, "dots")


def left_margin(dots: int) -> bytes:
    """``GS L nL nH`` — 左マージンをドット単位で設定する。"""
    return bytes([GS, 0x4C]) + _u16le(dots, "dots")


def real_time_status(kind: int) -> bytes:
    """``DLE EOT n`` — リアルタイムステータスを要求する (n=1..4)。"""
    if not 1 <= kind <= 4:
        raise ValueError(f"kind は 1..4 の範囲でなければなりません: {kind}")
    return bytes([DLE, EOT, kind])


def raster_header(width_bytes: int, height: int, mode: int = 0) -> bytes:
    """``GS v 0 m xL xH yL yH`` — ラスタビットイメージのヘッダ。

    Args:
        width_bytes: 1 行あたりのバイト数 (印字幅ドット数 ÷ 8)。
        height: 行数 (ドット)。
        mode: 0=等倍, 1=横倍, 2=縦倍, 3=縦横倍。
    """
    if mode not in (0, 1, 2, 3):
        raise ValueError(f"mode は 0..3 の範囲でなければなりません: {mode}")
    return (
        bytes([GS, 0x76, 0x30, mode])
        + _u16le(width_bytes, "width_bytes")
        + _u16le(height, "height")
    )


def text_line(text: str, encoding: str = "ascii") -> bytes:
    """ASCII テキストを 1 行として送るバイト列 (末尾に改行を付ける)。

    日本語には使えない。日本語は :mod:`itpp068.text` で画像化して印字する。
    """
    return text.encode(encoding, errors="replace") + bytes([LF])
