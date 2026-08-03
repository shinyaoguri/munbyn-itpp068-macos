"""画像を ESC/POS のラスタビットイメージ (``GS v 0``) に変換する。

ITPP068 は 80mm 幅 / 203dpi で、1 行あたり 576 ドットを印字できる。
本モジュールは Pillow の画像を 1bpp に落とし、``GS v 0`` のペイロードへ詰める。

``GS v 0`` のビットは「1 = 黒 (印字する)」だが、Pillow のモード ``"1"`` は
「1 = 白」なので、パッキング後に全バイトを反転する必要がある。
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps

from .commands import raster_header
from .errors import ImageError

#: 80mm 用紙での 1 行あたりの印字ドット数 (実測・仕様とも 576)。
PRINT_WIDTH_DOTS = 576

#: 58mm 用紙に切り替えた場合の 1 行あたりの印字ドット数。
PRINT_WIDTH_DOTS_58MM = 384

#: 1 回の ``GS v 0`` で送る最大行数。分割してもラスタは連続して印字される。
DEFAULT_CHUNK_ROWS = 128

#: バイト単位のビット反転テーブル (Pillow の「1=白」→ ESC/POS の「1=黒」)。
_INVERT = bytes(255 - i for i in range(256))

Align = Literal["left", "center", "right"]

type ImageSource = Image.Image | str | os.PathLike[str]


def load_image(source: ImageSource) -> Image.Image:
    """パス、または Pillow の画像を受け取り、Pillow の画像として返す。"""
    if isinstance(source, Image.Image):
        return source
    path = Path(source)
    if not path.exists():
        raise ImageError(f"画像ファイルが見つかりません: {path}")
    try:
        with Image.open(path) as opened:
            return opened.copy()
    except OSError as exc:
        raise ImageError(f"画像を読み込めません ({path}): {exc}") from exc


def _flatten(image: Image.Image) -> Image.Image:
    """透明部分を白で塗りつぶし、グレースケールにする。

    感熱紙は白なので、透明は「印字しない」= 白として扱うのが自然。
    """
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        canvas.alpha_composite(rgba)
        image = canvas
    return image.convert("L")


def prepare_image(
    source: Image.Image | str | os.PathLike[str],
    *,
    max_width: int = PRINT_WIDTH_DOTS,
    dither: bool = True,
    threshold: int = 128,
    invert: bool = False,
    canvas_width: int | None = None,
    align: Align = "left",
) -> Image.Image:
    """画像を印字用の 1bpp 画像 (モード ``"1"``) に整える。

    Args:
        source: Pillow の画像、または画像ファイルのパス。
        max_width: これを超える幅の画像は縦横比を保って縮小する。
        dither: ``True`` なら Floyd-Steinberg 誤差拡散 (写真向け)。
            ``False`` なら ``threshold`` による単純二値化 (線画・文字向け)。
        threshold: ``dither=False`` のときの二値化しきい値 (0..255)。
        invert: 白黒を反転する。
        canvas_width: 指定するとこの幅の白いキャンバスへ ``align`` に従って配置する。
            プリンタ側の揃え設定に依存せず位置が決まる。
        align: ``canvas_width`` 指定時の配置。

    Returns:
        幅が 8 の倍数に揃えられたモード ``"1"`` の画像。

    Raises:
        ImageError: 画像の幅または高さが 0 の場合、しきい値が範囲外の場合。
    """
    if not 0 <= threshold <= 255:
        raise ImageError(f"threshold は 0..255 の範囲でなければなりません: {threshold}")
    if max_width <= 0:
        raise ImageError(f"max_width は 1 以上でなければなりません: {max_width}")

    image = _flatten(load_image(source))
    if image.width == 0 or image.height == 0:
        raise ImageError(f"幅または高さが 0 の画像は印字できません: {image.size}")

    if invert:
        image = ImageOps.invert(image)

    if image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.LANCZOS)

    target_width = canvas_width if canvas_width is not None else image.width
    if target_width < image.width:
        raise ImageError(
            f"canvas_width ({target_width}) が画像の幅 ({image.width}) より小さくなっています。"
        )
    # GS v 0 は 1 行を丸ごとバイトで表すため、幅を 8 の倍数へ切り上げる。
    padded_width = -(-target_width // 8) * 8
    if padded_width != image.width:
        offset = {
            "left": 0,
            "center": (padded_width - image.width) // 2,
            "right": padded_width - image.width,
        }.get(align)
        if offset is None:
            raise ImageError(f"align は 'left'/'center'/'right' のいずれかです: {align!r}")
        canvas = Image.new("L", (padded_width, image.height), 255)
        canvas.paste(image, (offset, 0))
        image = canvas

    if dither:
        return image.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    binarized = image.point(lambda value: 255 if value >= threshold else 0)
    return binarized.convert("1", dither=Image.Dither.NONE)


def raster_payload(bitmap: Image.Image) -> bytes:
    """モード ``"1"`` の画像を ``GS v 0`` のビットデータへ変換する。

    Raises:
        ImageError: 画像がモード ``"1"`` でない、または幅が 8 の倍数でない場合。
    """
    if bitmap.mode != "1":
        raise ImageError(f"モード '1' の画像が必要です: {bitmap.mode}")
    if bitmap.width % 8:
        raise ImageError(f"幅は 8 の倍数でなければなりません: {bitmap.width}")
    return bitmap.tobytes().translate(_INVERT)


def raster_commands(
    bitmap: Image.Image, *, chunk_rows: int = DEFAULT_CHUNK_ROWS
) -> Iterator[bytes]:
    """モード ``"1"`` の画像を ``GS v 0`` コマンド列 (分割済み) として生成する。

    高さのある画像を 1 コマンドで送ると 1 回の USB 転送が長くなるため、
    ``chunk_rows`` 行ずつに分けて送る。ラスタは連続して印字されるので見た目は変わらない。
    """
    if chunk_rows <= 0:
        raise ImageError(f"chunk_rows は 1 以上でなければなりません: {chunk_rows}")
    payload = raster_payload(bitmap)
    stride = bitmap.width // 8
    if stride == 0 or bitmap.height == 0:
        return
    for top in range(0, bitmap.height, chunk_rows):
        rows = min(chunk_rows, bitmap.height - top)
        start = top * stride
        yield raster_header(stride, rows) + payload[start : start + rows * stride]


def image_bytes(
    source: Image.Image | str | os.PathLike[str],
    *,
    chunk_rows: int = DEFAULT_CHUNK_ROWS,
    **prepare_kwargs: object,
) -> bytes:
    """画像を印字用のバイト列へ一括変換する (``prepare_image`` + ``raster_commands``)。"""
    bitmap = prepare_image(source, **prepare_kwargs)  # type: ignore[arg-type]
    return b"".join(raster_commands(bitmap, chunk_rows=chunk_rows))


def solid_bar(width: int, height: int = 2) -> Image.Image:
    """区切り線などに使う、幅 ``width`` / 高さ ``height`` の黒帯 (モード ``"1"``)。"""
    if width <= 0 or height <= 0:
        raise ImageError(f"width と height は 1 以上でなければなりません: {width}x{height}")
    padded_width = -(-width // 8) * 8
    bar = Image.new("1", (padded_width, height), 1)  # モード "1" では 1 = 白
    bar.paste(0, (0, 0, width, height))  # 0 = 黒
    return bar
