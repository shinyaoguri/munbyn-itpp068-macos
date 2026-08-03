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


def render_pages(
    source: PdfSource,
    *,
    width: int = PRINT_WIDTH_DOTS,
    pages: Sequence[int] | None = None,
    supersample: int = DEFAULT_SUPERSAMPLE,
    rotation: int = 0,
    password: str | None = None,
) -> Iterator[Image.Image]:
    """PDF の各ページを、幅 ``width`` のグレースケール画像として順に返す。

    Args:
        source: PDF のパス、またはバイト列。
        width: 出力する画像の幅 (ドット)。通常は印字幅 576。
        pages: 印字するページ番号 (1 始まり)。``None`` なら全ページ。
        supersample: 内部描画の倍率。大きいほど綺麗だが遅く、メモリを使う。
        rotation: 回転角 (0/90/180/270)。横長の資料を 90 度回すと大きく印字できる。
        password: 暗号化された PDF のパスワード。

    Yields:
        幅 ``width`` のモード ``"L"`` の画像。

    Raises:
        PdfError: PDF を開けない、引数が不正、または描画に失敗した場合。
    """
    if width <= 0:
        raise PdfError(f"width は 1 以上でなければなりません: {width}")
    if supersample < 1:
        raise PdfError(f"supersample は 1 以上でなければなりません: {supersample}")
    if rotation not in _ROTATIONS:
        raise PdfError(f"rotation は 0/90/180/270 のいずれかです: {rotation}")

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

        for number in targets:
            page = document[number - 1]
            try:
                page_width, page_height = page.get_size()
                fitted = fitted_edge(page_width, page_height, rotation)
                if fitted <= 0:
                    raise PdfError(
                        f"{number} ページ目のサイズが不正です: {page.get_size()}"
                    )
                try:
                    rendered = page.render(
                        scale=width * supersample / fitted, rotation=rotation
                    ).to_pil()
                except PdfError:
                    raise
                except Exception as exc:
                    raise PdfError(
                        f"{number} ページ目を描画できません: {exc}"
                    ) from exc
            finally:
                with contextlib.suppress(Exception):
                    page.close()

            image = rendered.convert("L")
            if image.width != width:
                height = max(1, round(image.height * width / image.width))
                image = image.resize((width, height), Image.Resampling.LANCZOS)
            yield image
