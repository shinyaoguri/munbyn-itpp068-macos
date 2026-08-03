"""ファイルの種類を見分けて、適切な印字方法へ振り分ける。

``Printer.print_file`` と CLI の ``itpp068 print`` が使う。
「とりあえずこのファイルを刷りたい」という用途に応える層で、細かい制御が必要なら
``Printer.pdf`` / ``Printer.image`` / ``Printer.text`` を直接呼ぶ。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from PIL import Image, UnidentifiedImageError

from .errors import ITPP068Error

Kind = Literal["pdf", "image", "text"]

#: テキストとして読むファイルの拡張子。判定できなかったときの手掛かりに使う。
TEXT_SUFFIXES = frozenset(
    {".txt", ".text", ".md", ".markdown", ".csv", ".tsv", ".log", ".json", ".yaml",
     ".yml", ".toml", ".ini", ".rst", ".py", ".sh"}
)

#: テキストを読むときに順に試す文字コード。
TEXT_ENCODINGS = ("utf-8", "cp932")

#: テキストに現れてよい制御文字 (タブ・改行・復帰・改ページ・エスケープ)。
_ALLOWED_CONTROLS = frozenset({0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x1B})

#: これを超える割合で制御文字が現れたらバイナリとみなす。
_BINARY_CONTROL_RATIO = 0.05


def _looks_binary(data: bytes) -> bool:
    """バイト列がテキストではなさそうか判定する。

    cp932 は 0x80 や 0xFF を単独の文字として受け入れてしまうため、文字コードの
    デコードが通ることだけではテキストと判断できない。NUL バイトと制御文字の
    多さで見分ける (git がバイナリ判定に使う方法と同じ考え方)。
    """
    if not data:
        return False
    if b"\x00" in data:
        return True
    controls = sum(1 for byte in data if byte < 0x20 and byte not in _ALLOWED_CONTROLS)
    return controls / len(data) > _BINARY_CONTROL_RATIO


class UnsupportedDocumentError(ITPP068Error):
    """印字方法を決められないファイル。"""


def detect_kind(source: str | os.PathLike[str]) -> Kind:
    """ファイルの種類を判定する。

    拡張子ではなく中身を優先して見る。拡張子が無い、あるいは実態と食い違うファイルでも
    正しく扱えるようにするため。

    Raises:
        UnsupportedDocumentError: 対応する種類を決められない場合。
    """
    path = Path(source)
    if not path.is_file():
        raise UnsupportedDocumentError(f"ファイルが見つかりません: {path}")

    with path.open("rb") as handle:
        head = handle.read(1024)

    if not head:
        raise UnsupportedDocumentError(f"中身が空のファイルです: {path}")

    # PDF は先頭の %PDF- で確実に判別できる (前に空白等が混じる例に備えて少し探す)。
    if head.lstrip()[:5] == b"%PDF-" or b"%PDF-" in head[:64]:
        return "pdf"

    try:
        with Image.open(path) as image:
            image.verify()
        return "image"
    except (UnidentifiedImageError, OSError, ValueError):
        pass

    if not _looks_binary(head) and _decode(head) is not None:
        return "text"

    if path.suffix.lower() in TEXT_SUFFIXES:
        raise UnsupportedDocumentError(
            f"{path} をテキストとして読めません。"
            f"対応している文字コードは {', '.join(TEXT_ENCODINGS)} です。"
        )
    raise UnsupportedDocumentError(
        f"印字方法を判別できないファイルです: {path}\n"
        "PDF・画像 (PNG/JPEG など)・テキストに対応しています。"
    )


def _decode(data: bytes) -> str | None:
    """バイト列をテキストとして解釈する。できなければ ``None``。"""
    for encoding in TEXT_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def read_text(source: str | os.PathLike[str]) -> str:
    """テキストファイルを読む。

    Raises:
        UnsupportedDocumentError: どの文字コードでも解釈できない場合。
    """
    path = Path(source)
    text = _decode(path.read_bytes())
    if text is None:
        raise UnsupportedDocumentError(
            f"{path} をテキストとして読めません。"
            f"対応している文字コードは {', '.join(TEXT_ENCODINGS)} です。"
        )
    return text
