"""日本語を描画できるフォントの解決。

ITPP068 の 2 バイト文字モードは GB18030 (中国語) 系のため、日本語の漢字を
テキストモードで印字すると化ける。本ライブラリは日本語を Pillow でビットマップに
組版してからラスタ画像として送るため、日本語グリフを持つフォントが必要になる。

macOS には標準でヒラギノ角ゴシックが入っているのでそれを既定とし、
環境変数 ``ITPP068_FONT`` / ``ITPP068_FONT_BOLD`` で上書きできる。
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from .errors import FontNotFoundError


@dataclass(frozen=True)
class FontSpec:
    """フォントファイルと、TTC 内のフェイス番号。"""

    path: Path
    index: int = 0


#: 通常字面の候補 (前にあるものほど優先)。macOS の標準フォントを優先し、
#: CI などの Linux 環境でも動くよう Noto CJK を後ろに置く。
REGULAR_CANDIDATES: tuple[FontSpec, ...] = (
    FontSpec(Path("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc")),
    FontSpec(Path("/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc")),
    FontSpec(Path("/System/Library/Fonts/Hiragino Sans GB.ttc")),
    FontSpec(Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")),
    FontSpec(Path("/Library/Fonts/Arial Unicode.ttf")),
    FontSpec(Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")),
    FontSpec(Path("/usr/share/fonts/opentype/noto/NotoSansCJK-VF.otf.ttc")),
    FontSpec(Path("/usr/share/fonts/truetype/fonts-japanese-gothic.ttf")),
)

#: 太字字面の候補。感熱紙では細い字が飛びやすいため、太字は 1 段重いウェイトを使う。
BOLD_CANDIDATES: tuple[FontSpec, ...] = (
    FontSpec(Path("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc")),
    FontSpec(Path("/System/Library/Fonts/ヒラギノ角ゴシック W7.ttc")),
    FontSpec(Path("/System/Library/Fonts/Hiragino Sans GB.ttc"), index=1),
    FontSpec(Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")),
    FontSpec(Path("/Library/Fonts/Arial Unicode.ttf")),
    FontSpec(Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")),
    FontSpec(Path("/usr/share/fonts/opentype/noto/NotoSansCJK-VF.otf.ttc")),
    FontSpec(Path("/usr/share/fonts/truetype/fonts-japanese-gothic.ttf")),
)

_ENV_REGULAR = "ITPP068_FONT"
_ENV_BOLD = "ITPP068_FONT_BOLD"


def font_spec(value: FontSpec | str | Path) -> FontSpec:
    """フォント指定を :class:`FontSpec` に正規化する。

    文字列は ``"/path/to/font.ttf"`` のほか、TTC のフェイスを選ぶ
    ``"/path/to/font.ttc:2"`` 形式も受け付ける。

    Raises:
        FontNotFoundError: 指すファイルが存在しない場合。
    """
    if isinstance(value, FontSpec):
        spec = value
    elif isinstance(value, Path):
        spec = FontSpec(value)
    else:
        path_part, _, index_part = value.rpartition(":")
        spec = (
            FontSpec(Path(path_part), int(index_part))
            if path_part and index_part.isdigit()
            else FontSpec(Path(value))
        )
    if not spec.path.is_file():
        raise FontNotFoundError(f"フォントファイルがありません: {spec.path}")
    return spec


def _from_env(name: str) -> FontSpec | None:
    """``ITPP068_FONT=/path/to/font.ttc:2`` 形式の環境変数を解釈する。"""
    raw = os.environ.get(name)
    if not raw:
        return None
    path_part, _, index_part = raw.rpartition(":")
    if path_part and index_part.isdigit():
        return FontSpec(Path(path_part), int(index_part))
    return FontSpec(Path(raw))


@lru_cache(maxsize=8)
def resolve_font(*, bold: bool = False) -> FontSpec:
    """実際に存在する日本語フォントを 1 つ選ぶ。

    Raises:
        FontNotFoundError: 候補がどれも見つからなかった場合。
    """
    override = _from_env(_ENV_BOLD if bold else _ENV_REGULAR)
    if override is not None:
        if not override.path.exists():
            raise FontNotFoundError(
                f"{_ENV_BOLD if bold else _ENV_REGULAR} が指すフォントがありません: {override.path}"
            )
        return override

    candidates = BOLD_CANDIDATES if bold else REGULAR_CANDIDATES
    for spec in candidates:
        if spec.path.exists():
            return spec

    # 太字候補が無ければ通常字面で代用する (重さは stroke_width でも補える)。
    if bold:
        return resolve_font(bold=False)

    # 既知のパスに無ければ fontconfig に日本語フォントを尋ねる。
    discovered = _from_fontconfig()
    if discovered is not None:
        return discovered

    raise FontNotFoundError(
        "日本語を描画できるフォントが見つかりません。"
        f"環境変数 {_ENV_REGULAR} でフォントファイルのパスを指定してください "
        "(例: ITPP068_FONT=/path/to/NotoSansJP.ttf)。"
    )


def _from_fontconfig() -> FontSpec | None:
    """``fc-match`` で日本語を描画できるフォントを探す (Linux などの保険)。"""
    fc_match = shutil.which("fc-match")
    if fc_match is None:
        return None
    try:
        result = subprocess.run(
            [fc_match, "-f", "%{file}", "sans-serif:lang=ja"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    path = Path(result.stdout.strip())
    return FontSpec(path) if result.returncode == 0 and path.is_file() else None


@lru_cache(maxsize=64)
def load_font(
    size: int, *, bold: bool = False, spec: FontSpec | None = None
) -> ImageFont.FreeTypeFont:
    """指定サイズ (ピクセル) のフォントを読み込む。結果はキャッシュされる。

    Args:
        size: 字面の高さ (ピクセル)。
        bold: 太字字面を使う。``spec`` を渡した場合は無視される。
        spec: 使うフォントを明示する。省略時は候補から自動で選ぶ。

    Raises:
        FontNotFoundError: フォントが見つからない、または読み込めない場合。
    """
    if size <= 0:
        raise ValueError(f"size は 1 以上でなければなりません: {size}")
    if spec is None:
        spec = resolve_font(bold=bold)
    try:
        return ImageFont.truetype(str(spec.path), size, index=spec.index)
    except OSError as exc:
        raise FontNotFoundError(f"フォントを読み込めません ({spec.path}): {exc}") from exc


def available_fonts() -> list[FontSpec]:
    """このマシンに実在する候補フォントを列挙する (診断用)。"""
    seen: dict[tuple[Path, int], FontSpec] = {}
    for spec in (*REGULAR_CANDIDATES, *BOLD_CANDIDATES):
        if spec.path.exists():
            seen.setdefault((spec.path, spec.index), spec)
    return list(seen.values())
