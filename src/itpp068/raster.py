"""画像を ESC/POS のラスタビットイメージ (``GS v 0``) に変換する。

ITPP068 は 80mm 幅 / 203dpi で、1 行あたり 576 ドットを印字できる。
本モジュールは Pillow の画像を 1bpp に落とし、``GS v 0`` のペイロードへ詰める。

``GS v 0`` のビットは「1 = 黒 (印字する)」だが、Pillow のモード ``"1"`` は
「1 = 白」なので、パッキング後に全バイトを反転する必要がある。
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Literal

from PIL import Image, ImageChops, ImageFilter, ImageOps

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

#: 二値化の方式。
#:
#: ``none``
#:     しきい値で切るだけ。文字・線画・ロゴ向け。写真は黒く潰れる。
#: ``floyd-steinberg``
#:     誤差拡散の定番。階調はよく出るが、サーマルでは全体に暗く沈みやすい。
#: ``atkinson``
#:     誤差の 6/8 だけを拡散し、残りを捨てる方式。階調の再現は犠牲になるが
#:     コントラストが強く出て、細部の輪郭がはっきりする。明部はより白く、
#:     暗部はより黒くなる (実測: 階調 200 の面は理論値 0.216 に対し黒画素 0.148、
#:     階調 32 の面は完全な黒になる)。
#:     ドットが滲んで全体が暗く沈むサーマル印字では、この強さが効く。
#: ``bayer``
#:     組織的ディザ。規則的な網点になるので平坦な面が安定する。
type Dither = Literal["none", "floyd-steinberg", "atkinson", "bayer"]

#: 真偽値で指定されたときの対応付け (以前の API との互換のため)。
_BOOL_DITHER: dict[bool, Dither] = {True: "floyd-steinberg", False: "none"}

type DitherSpec = bool | Dither

type ImageSource = Image.Image | str | os.PathLike[str]

#: 8x8 の Bayer 行列 (組織的ディザのしきい値マップ)。
_BAYER8 = (
    (0, 32, 8, 40, 2, 34, 10, 42),
    (48, 16, 56, 24, 50, 18, 58, 26),
    (12, 44, 4, 36, 14, 46, 6, 38),
    (60, 28, 52, 20, 62, 30, 54, 22),
    (3, 35, 11, 43, 1, 33, 9, 41),
    (51, 19, 59, 27, 49, 17, 57, 25),
    (15, 47, 7, 39, 13, 45, 5, 37),
    (63, 31, 55, 23, 61, 29, 53, 21),
)

#: Atkinson ディザで誤差を配る相対位置。
_ATKINSON_NEIGHBOURS = ((1, 0), (2, 0), (-1, 1), (0, 1), (1, 1), (0, 2))

#: 指定できる二値化方式の一覧 (CLI の選択肢にも使う)。
DITHER_METHODS: tuple[Dither, ...] = ("none", "floyd-steinberg", "atkinson", "bayer")


def normalize_dither(dither: DitherSpec) -> Dither:
    """``True``/``False`` を含む指定を方式名へ正規化する。"""
    if isinstance(dither, bool):
        return _BOOL_DITHER[dither]
    if dither not in DITHER_METHODS:
        raise ImageError(
            f"未対応の二値化方式です: {dither!r} "
            "(none / floyd-steinberg / atkinson / bayer)"
        )
    return dither


def adjust_tone(
    image: Image.Image,
    *,
    gamma: float = 1.0,
    sharpen: float = 0.0,
) -> Image.Image:
    """二値化する前に階調を整える。

    サーマルヘッドは熱で感熱紙を発色させるため、ドットが隣へ滲んで原画より暗く出る。
    ``gamma`` を 1 より大きくすると中間調が持ち上がり、印字結果が原画に近づく。

    Args:
        image: モード ``"L"`` の画像。
        gamma: 1.0 で変化なし。大きいほど明るくなる (1.4〜1.8 が実用域)。
        sharpen: アンシャープマスクの強さ。0 で無効。縮小で甘くなった輪郭を締める。

    Raises:
        ImageError: 引数が範囲外の場合。
    """
    if gamma <= 0:
        raise ImageError(f"gamma は 0 より大きくなければなりません: {gamma}")
    if sharpen < 0:
        raise ImageError(f"sharpen は 0 以上でなければなりません: {sharpen}")

    result = image
    if sharpen:
        result = result.filter(
            ImageFilter.UnsharpMask(radius=1.0, percent=round(sharpen * 100), threshold=2)
        )
    if gamma != 1.0:
        result = result.point([round(255 * (i / 255) ** (1 / gamma)) for i in range(256)])
    return result


def _atkinson(image: Image.Image) -> Image.Image:
    """Atkinson ディザ。誤差の 6/8 だけを近傍へ配り、残り 2/8 を捨てる。

    誤差を捨てるぶん平均濃度は原画からずれるが、そのかわりコントラストが立ち、
    輪郭や細部が読み取りやすくなる。滲んで暗く沈むサーマル印字と相性がよい。
    """
    width, height = image.size
    source = image.tobytes()
    errors = [0.0] * (width * height)
    out = bytearray(width * height)
    for y in range(height):
        row = y * width
        for x in range(width):
            index = row + x
            value = source[index] + errors[index]
            new = 255 if value >= 128 else 0
            out[index] = new
            delta = (value - new) / 8.0
            if not delta:
                continue
            for dx, dy in _ATKINSON_NEIGHBOURS:
                nx, ny = x + dx, y + dy
                if 0 <= nx < width and ny < height:
                    errors[ny * width + nx] += delta
    return Image.frombytes("L", (width, height), bytes(out))


def _bayer(image: Image.Image) -> Image.Image:
    """組織的ディザ。しきい値マップとの比較なので高速。"""
    tile = Image.new("L", (8, 8))
    tile.putdata([round((value + 0.5) * 255 / 64) for row in _BAYER8 for value in row])
    matrix = Image.new("L", image.size)
    for y in range(0, image.height, 8):
        for x in range(0, image.width, 8):
            matrix.paste(tile, (x, y))
    # subtract は 0 でクリップされるので、正の画素が「元画像 > しきい値」を意味する。
    return ImageChops.subtract(image, matrix).point(lambda v: 255 if v > 0 else 0)


def binarize(
    image: Image.Image,
    *,
    dither: DitherSpec = "floyd-steinberg",
    threshold: int = 128,
) -> Image.Image:
    """モード ``"L"`` の画像を 1bpp (モード ``"1"``) へ落とす。

    Args:
        image: モード ``"L"`` の画像。
        dither: 二値化の方式。``True``/``False`` も受け付ける (それぞれ
            ``floyd-steinberg``/``none``)。
        threshold: ``none`` のときのしきい値 (0..255)。

    Raises:
        ImageError: 方式名が未対応、またはしきい値が範囲外の場合。
    """
    if not 0 <= threshold <= 255:
        raise ImageError(f"threshold は 0..255 の範囲でなければなりません: {threshold}")
    method = normalize_dither(dither)
    match method:
        case "none":
            gray = image.point(lambda value: 255 if value >= threshold else 0)
        case "floyd-steinberg":
            return image.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
        case "atkinson":
            gray = _atkinson(image)
        case "bayer":
            gray = _bayer(image)
    return gray.convert("1", dither=Image.Dither.NONE)


def binarize_mixed(
    image: Image.Image,
    photo_boxes: Sequence[tuple[int, int, int, int]],
    *,
    threshold: int = 190,
    photo_dither: DitherSpec = "atkinson",
    photo_gamma: float = 1.8,
    photo_sharpen: float = 0.8,
) -> Image.Image:
    """文字と写真が混在する画像を、領域ごとに使い分けて二値化する。

    文字はしきい値で切ると輪郭が締まるが、同じ処理を写真にかけると黒く潰れる。
    逆に写真向けの誤差拡散を小さな文字にかけると滲んで読みにくくなる。
    ``photo_boxes`` で示された矩形だけディザをかけ、残りはしきい値で処理する。

    Args:
        image: モード ``"L"`` の画像。
        photo_boxes: 写真として扱う矩形 ``(left, top, right, bottom)`` の列。
            画素単位。範囲外にはみ出していても切り詰められる。
        threshold: 文字部分のしきい値。
        photo_dither: 写真部分の二値化方式。
        photo_gamma: 写真部分に適用するガンマ。
        photo_sharpen: 写真部分に適用するアンシャープマスクの強さ。

    Returns:
        モード ``"1"`` の画像。
    """
    text_layer = binarize(image, dither="none", threshold=threshold)
    if not photo_boxes:
        return text_layer

    result = text_layer.convert("L")
    for box in photo_boxes:
        left, top, right, bottom = (round(value) for value in box)
        left, top = max(0, left), max(0, top)
        right, bottom = min(image.width, right), min(image.height, bottom)
        if right - left < 1 or bottom - top < 1:
            continue
        region = adjust_tone(
            image.crop((left, top, right, bottom)),
            gamma=photo_gamma,
            sharpen=photo_sharpen,
        )
        result.paste(binarize(region, dither=photo_dither).convert("L"), (left, top))
    return result.convert("1", dither=Image.Dither.NONE)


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
    dither: DitherSpec = True,
    threshold: int = 128,
    gamma: float = 1.0,
    sharpen: float = 0.0,
    invert: bool = False,
    canvas_width: int | None = None,
    align: Align = "left",
) -> Image.Image:
    """画像を印字用の 1bpp 画像 (モード ``"1"``) に整える。

    Args:
        source: Pillow の画像、または画像ファイルのパス。
        max_width: これを超える幅の画像は縦横比を保って縮小する。
        dither: 二値化の方式 (:data:`Dither` 参照)。``True`` は
            ``floyd-steinberg``、``False`` は ``none`` と同じ。
        threshold: ``none`` のときの二値化しきい値 (0..255)。
        gamma: 二値化前のガンマ補正。1 より大きくすると明るくなる。
            サーマルはドットが滲んで暗く出るため、写真では 1.4〜1.8 が実用域。
        sharpen: 二値化前のアンシャープマスクの強さ。0 で無効。
        invert: 白黒を反転する。
        canvas_width: 指定するとこの幅の白いキャンバスへ ``align`` に従って配置する。
            プリンタ側の揃え設定に依存せず位置が決まる。
        align: ``canvas_width`` 指定時の配置。

    Returns:
        幅が 8 の倍数に揃えられたモード ``"1"`` の画像。

    Raises:
        ImageError: 画像の寸法や引数が不正な場合。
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

    image = adjust_tone(image, gamma=gamma, sharpen=sharpen)
    return binarize(image, dither=dither, threshold=threshold)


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
