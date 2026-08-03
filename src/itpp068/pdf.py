"""PDF を印字用のラスタ画像へ変換する。

描画には `pypdfium2 <https://pypi.org/project/pypdfium2/>`_ を使う。BSD-3-Clause /
Apache-2.0 で、外部バイナリの導入を必要としない自己完結した wheel が配布されている
ため、MIT の本プロジェクトから追加依存として扱いやすい。
(PyMuPDF は AGPL のため採用していない。)

追加依存なので既定では入らない。``pip install 'itpp068[pdf]'`` で導入する。

A4 の PDF を 80mm 幅へ収めると約 1/3 に縮む。縮小後の文字はアンチエイリアスで
淡い灰色になり、通常の二値化しきい値 (128) ではほとんど消えてしまう。そのため
PDF では既定のしきい値を高くし、いったん 2 倍の解像度で描画してから縮小する。
"""

from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from .errors import ITPP068Error
from .raster import PRINT_WIDTH_DOTS

#: PDF 由来の画像を二値化するときの既定のしきい値。
#:
#: 縮小されたアンチエイリアス文字は淡いため、画像用の既定 (128) では文字が消える。
#: 実測では 128 でほぼ判読不能、160 で部分的に欠け、190 で安定して読めた。
DEFAULT_THRESHOLD = 190

#: 描画時の内部倍率。この倍率で描いてから目的の幅へ縮小する。
#: 細い線を落とさずに済むため、等倍で描くより文字が読みやすくなる。
DEFAULT_SUPERSAMPLE = 2

#: ページの間に空ける余白 (ドット)。
DEFAULT_PAGE_GAP_DOTS = 24

type PdfSource = str | os.PathLike[str] | bytes

_ROTATIONS = (0, 90, 180, 270)


class PdfError(ITPP068Error):
    """PDF を読み込めない、または描画できない。"""


def _pdfium() -> Any:
    """pypdfium2 を読み込む。入っていなければ導入方法を示して失敗する。"""
    try:
        import pypdfium2
    except ImportError as exc:
        raise PdfError(
            "PDF の印字には pypdfium2 が必要です。"
            "`pip install 'itpp068[pdf]'` で導入してください。"
        ) from exc
    return pypdfium2


def _open(source: PdfSource, password: str | None) -> Any:
    """PDF を開く。パスでもバイト列でも受け取る。"""
    pdfium = _pdfium()
    if not isinstance(source, bytes):
        path = Path(source)
        if not path.is_file():
            raise PdfError(f"PDF が見つかりません: {path}")
        source = path
    try:
        return pdfium.PdfDocument(source, password=password)
    except Exception as exc:
        hint = "（パスワードが必要かもしれません）" if password is None else ""
        raise PdfError(f"PDF を開けません{hint}: {exc}") from exc


def fitted_edge(page_width: float, page_height: float, rotation: int) -> float:
    """回転後に用紙の幅へ合わせるべき辺の長さを返す。

    90/270 度回すと縦横が入れ替わるので、拡大率の基準にする辺も入れ替わる。
    ここを間違えると、横長ページを 90 度回したときに必要より小さく描画してから
    拡大することになり、輪郭がぼやける。

    Args:
        page_width: PDF のページ幅 (pt)。
        page_height: PDF のページ高さ (pt)。
        rotation: 回転角 (0/90/180/270)。
    """
    return page_height if rotation in (90, 270) else page_width


@contextmanager
def _document(source: PdfSource, password: str | None) -> Iterator[Any]:
    """PDF を開き、使い終わったら必ず閉じる。

    閉じ忘れると pypdfium2 が終了時に「まだ開いている」と警告を出す。
    """
    document = _open(source, password)
    try:
        yield document
    finally:
        with contextlib.suppress(Exception):
            document.close()


def page_count(source: PdfSource, *, password: str | None = None) -> int:
    """PDF のページ数を返す。"""
    with _document(source, password) as document:
        return len(document)


def parse_pages(spec: str, total: int) -> list[int]:
    """``"1-3,5"`` のようなページ指定を 1 始まりの番号リストへ展開する。

    Args:
        spec: ページ指定。``"2"``、``"1-3"``、``"1-3,5,8-10"`` の形式。
        total: PDF の総ページ数。範囲の検査に使う。

    Raises:
        PdfError: 書式が不正、または存在しないページを指した場合。
    """
    pages: list[int] = []
    for part in spec.split(","):
        chunk = part.strip()
        if not chunk:
            continue
        if match := re.fullmatch(r"(\d+)\s*-\s*(\d+)", chunk):
            start, end = int(match.group(1)), int(match.group(2))
            if start > end:
                raise PdfError(f"ページ範囲の開始が終了より後です: {chunk!r}")
            pages.extend(range(start, end + 1))
        elif chunk.isdigit():
            pages.append(int(chunk))
        else:
            raise PdfError(f"ページ指定を解釈できません: {chunk!r} (例: '1-3,5')")

    if not pages:
        raise PdfError(f"ページ指定が空です: {spec!r}")
    if out_of_range := sorted({p for p in pages if not 1 <= p <= total}):
        raise PdfError(
            f"存在しないページを指定しています: {out_of_range} "
            f"(この PDF は {total} ページです)"
        )
    return pages


@dataclass(frozen=True)
class RenderedPage:
    """描画した 1 ページと、そのページに埋め込まれた画像の位置。"""

    #: ページ番号 (1 始まり)。
    number: int
    #: 幅を揃えたモード ``"L"`` の画像。
    image: Image.Image
    #: 埋め込み画像の矩形 ``(left, top, right, bottom)``。``image`` と同じ画素座標。
    photo_boxes: tuple[tuple[int, int, int, int], ...]


def _photo_boxes(page: Any, scale: float, content: Box) -> list[tuple[int, ...]]:
    """ページに埋め込まれた画像の位置を、描画後の画素座標で返す。

    PDF は左下原点・y 上向き、描画結果は左上原点・y 下向きなので上下を入れ替える。
    余白を切り詰めている場合は、切り出し範囲の左上が原点になる。
    位置は PDFium が保持している実際の値なので、見た目からの推測より確実。

    Args:
        page: 対象のページ。
        scale: 描画倍率。
        content: 描画した範囲 ``(left, bottom, right, top)`` (PDF 座標)。
    """
    try:
        import pypdfium2.raw as raw

        objects = list(page.get_objects())
    except Exception:
        return []  # 取得できない PDF でも印字自体は続けられるようにする

    origin_x, content_top = content[0], content[3]
    boxes: list[tuple[int, ...]] = []
    for obj in objects:
        if getattr(obj, "type", None) != raw.FPDF_PAGEOBJ_IMAGE:
            continue
        try:
            left, bottom, right, top = obj.get_bounds()
        except Exception:
            continue
        boxes.append(
            (
                round((left - origin_x) * scale),
                round((content_top - top) * scale),
                round((right - origin_x) * scale),
                round((content_top - bottom) * scale),
            )
        )
    return boxes


#: 余白を検出するときの下見描画の幅 (ピクセル)。粗くてよいので小さくする。
_PROBE_WIDTH = 200

#: この値より暗い画素を「インクがある」とみなす。
#: スキャン紙のわずかな地色を拾わないよう、真っ白より少し余裕を持たせる。
_INK_THRESHOLD = 245

type Box = tuple[float, float, float, float]


def _ink_bbox(page: Any, page_width: float, page_height: float) -> Box | None:
    """ページのうち実際に何か描かれている範囲を PDF 座標 (左下原点) で返す。

    粗い解像度で一度描いてから、白でない画素の外接矩形を取る。ページに設定された
    CropBox ではなく実際のインクの位置を見るので、余白がどれだけあっても切り詰められる。

    Returns:
        ``(left, bottom, right, top)``。真っ白なページなら ``None``。
    """
    if page_width <= 0 or page_height <= 0:
        return None
    try:
        probe = page.render(scale=_PROBE_WIDTH / page_width).to_pil().convert("L")
    except Exception:
        return None
    box = probe.point(lambda value: 255 if value < _INK_THRESHOLD else 0).getbbox()
    if box is None:
        return None

    left, top, right, bottom = box
    scale_x, scale_y = page_width / probe.width, page_height / probe.height
    # 下見は粗いので、1 画素ぶん外側へ広げて取りこぼしを防ぐ。
    return (
        max(0.0, (left - 1) * scale_x),
        max(0.0, page_height - (bottom + 1) * scale_y),
        min(page_width, (right + 1) * scale_x),
        min(page_height, page_height - (top - 1) * scale_y),
    )


def rotate_crop(crop: Box, rotation: int) -> Box:
    """切り落とし量の指定を、回転後の座標系に合わせて回す。

    pypdfium2 の ``crop`` は回転**後**の出力を基準に解釈される。90 度回すと
    元の下辺が左辺に来るので、指定する順番もそれに合わせて入れ替える必要がある。
    ここを間違えると「Crop exceeds page dimensions」で失敗するか、意図しない
    位置が切り落とされる。

    Args:
        crop: 回転前の ``(左, 下, 右, 上)`` の切り落とし量。
        rotation: 回転角 (0/90/180/270)。
    """
    left, bottom, right, top = crop
    match rotation:
        case 90:
            return (bottom, right, top, left)
        case 180:
            return (right, top, left, bottom)
        case 270:
            return (top, left, bottom, right)
        case _:
            return crop


def _content_boxes(
    document: Any, targets: Sequence[int], margin_pt: float
) -> dict[int, Box]:
    """印字するページごとの切り出し範囲を決める。

    ページの寸法が揃っている場合は全ページの和集合を使う。ページごとに切り詰めると
    ページによって拡大率が変わり、同じ資料なのに文字の大きさがばらついてしまうため。
    寸法が揃っていない場合はページ単位で切り詰める。
    """
    sizes: dict[int, tuple[float, float]] = {}
    boxes: dict[int, Box] = {}
    for number in dict.fromkeys(targets):
        page = document[number - 1]
        try:
            page_width, page_height = page.get_size()
            sizes[number] = (page_width, page_height)
            boxes[number] = _ink_bbox(page, page_width, page_height) or (
                0.0,
                0.0,
                page_width,
                page_height,
            )
        finally:
            with contextlib.suppress(Exception):
                page.close()

    uniform = len({(round(w, 1), round(h, 1)) for w, h in sizes.values()}) == 1
    if uniform and len(boxes) > 1:
        merged = (
            min(box[0] for box in boxes.values()),
            min(box[1] for box in boxes.values()),
            max(box[2] for box in boxes.values()),
            max(box[3] for box in boxes.values()),
        )
        boxes = dict.fromkeys(boxes, merged)

    if margin_pt:
        boxes = {
            number: (
                max(0.0, box[0] - margin_pt),
                max(0.0, box[1] - margin_pt),
                min(sizes[number][0], box[2] + margin_pt),
                min(sizes[number][1], box[3] + margin_pt),
            )
            for number, box in boxes.items()
        }
    return boxes


def render(
    source: PdfSource,
    *,
    width: int = PRINT_WIDTH_DOTS,
    pages: Sequence[int] | None = None,
    supersample: int = DEFAULT_SUPERSAMPLE,
    rotation: int = 0,
    password: str | None = None,
    trim: bool = True,
    margin_dots: int = 0,
) -> Iterator[RenderedPage]:
    """PDF の各ページを、埋め込み画像の位置とともに返す。

    引数は :func:`render_pages` と同じ。文字と写真で二値化を使い分けたいときに使う。

    Note:
        ``rotation`` を指定した場合、埋め込み画像の位置は返さない (空になる)。
        回転後の座標対応が保証できないため。
    """
    yield from _render(
        source,
        width=width,
        pages=pages,
        supersample=supersample,
        rotation=rotation,
        password=password,
        trim=trim,
        margin_dots=margin_dots,
    )


def render_pages(
    source: PdfSource,
    *,
    width: int = PRINT_WIDTH_DOTS,
    pages: Sequence[int] | None = None,
    supersample: int = DEFAULT_SUPERSAMPLE,
    rotation: int = 0,
    password: str | None = None,
    trim: bool = True,
    margin_dots: int = 0,
) -> Iterator[Image.Image]:
    """PDF の各ページを、幅 ``width`` のグレースケール画像として順に返す。

    Args:
        source: PDF のパス、またはバイト列。
        width: 出力する画像の幅 (ドット)。通常は印字幅 576。
        pages: 印字するページ番号 (1 始まり)。``None`` なら全ページ。
        supersample: 内部描画の倍率。大きいほど綺麗だが遅く、メモリを使う。
        rotation: 回転角 (0/90/180/270)。横長の資料を 90 度回すと大きく印字できる。
        password: 暗号化された PDF のパスワード。
        trim: ページの余白を切り詰め、内容を紙幅いっぱいに広げる。
        margin_dots: 切り詰めたあとに残す余白 (出力側のドット数)。

    Yields:
        幅 ``width`` のモード ``"L"`` の画像。

    Raises:
        PdfError: PDF を開けない、引数が不正、または描画に失敗した場合。
    """
    for rendered in _render(
        source,
        width=width,
        pages=pages,
        supersample=supersample,
        rotation=rotation,
        password=password,
        trim=trim,
        margin_dots=margin_dots,
    ):
        yield rendered.image


def _render(
    source: PdfSource,
    *,
    width: int,
    pages: Sequence[int] | None,
    supersample: int,
    rotation: int,
    password: str | None,
    trim: bool,
    margin_dots: int,
) -> Iterator[RenderedPage]:
    """描画の実体。``render`` と ``render_pages`` が共有する。"""
    if width <= 0:
        raise PdfError(f"width は 1 以上でなければなりません: {width}")
    if supersample < 1:
        raise PdfError(f"supersample は 1 以上でなければなりません: {supersample}")
    if rotation not in _ROTATIONS:
        raise PdfError(f"rotation は 0/90/180/270 のいずれかです: {rotation}")
    if margin_dots < 0:
        raise PdfError(f"margin_dots は 0 以上でなければなりません: {margin_dots}")

    with _document(source, password) as document:
        total = len(document)
        if total == 0:
            raise PdfError("ページが 1 つもない PDF です。")

        targets = list(pages) if pages is not None else list(range(1, total + 1))
        if out_of_range := sorted({p for p in targets if not 1 <= p <= total}):
            raise PdfError(
                f"存在しないページを指定しています: {out_of_range} "
                f"(この PDF は {total} ページです)"
            )

        content: dict[int, Box] = {}
        if trim:
            first = document[0]
            try:
                reference_width = first.get_size()[0]
            finally:
                with contextlib.suppress(Exception):
                    first.close()
            # margin_dots は出力側の単位なので、いったん PDF の単位へ戻す。
            margin_pt = margin_dots * reference_width / max(1, width)
            content = _content_boxes(document, targets, margin_pt)

        for number in targets:
            page = document[number - 1]
            try:
                page_width, page_height = page.get_size()
                box = content.get(number, (0.0, 0.0, page_width, page_height))
                box_width, box_height = box[2] - box[0], box[3] - box[1]
                fitted = fitted_edge(box_width, box_height, rotation)
                if fitted <= 0:
                    raise PdfError(
                        f"{number} ページ目のサイズが不正です: {page.get_size()}"
                    )
                scale = width * supersample / fitted
                # crop は各辺から切り落とす量を、回転後の座標系で指定する。
                crop = rotate_crop(
                    (box[0], box[1], page_width - box[2], page_height - box[3]),
                    rotation,
                )
                try:
                    rendered = page.render(
                        scale=scale, rotation=rotation, crop=crop
                    ).to_pil()
                except PdfError:
                    raise
                except Exception as exc:
                    raise PdfError(
                        f"{number} ページ目を描画できません: {exc}"
                    ) from exc
                # 回転すると PDF 座標と画素座標の対応が変わるため、
                # 位置を保証できる回転なしのときだけ埋め込み画像を報告する。
                boxes = (
                    _photo_boxes(page, scale, box) if rotation == 0 else []
                )
            finally:
                with contextlib.suppress(Exception):
                    page.close()

            image = rendered.convert("L")
            if image.width != width:
                ratio = width / image.width
                height = max(1, round(image.height * ratio))
                image = image.resize((width, height), Image.Resampling.LANCZOS)
                boxes = [tuple(round(v * ratio) for v in box) for box in boxes]
            yield RenderedPage(
                number=number,
                image=image,
                photo_boxes=tuple(box for box in boxes),  # type: ignore[misc]
            )
