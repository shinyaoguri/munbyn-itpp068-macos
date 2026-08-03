"""日本語テキストの組版。

ITPP068 のテキストモードは GB18030 (中国語) 系のため日本語の漢字が化ける。
そこで本ライブラリは、Pillow で 576 ドット幅のビットマップへ組版してから
ラスタ画像 (``GS v 0``) として送る。これにより任意の日本語・任意の字形が確実に出る。

折り返しは全角/半角混在を考慮し、行頭・行末の禁則処理 (ぶら下げと追い出し) を行う。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from .fonts import FontSpec, load_font
from .raster import PRINT_WIDTH_DOTS

Align = Literal["left", "center", "right"]

#: 行頭に置いてはいけない文字 (句読点、閉じ括弧、長音・拗促音など)。
NO_LINE_START = frozenset(
    "、。，．,.:;：；?!？！)]}）］｝〉》」』】〕〙〗"
    "ぁぃぅぇぉっゃゅょゎゕゖァィゥェォッャュョヮヵヶ"
    "ーゝゞヽヾ々〻‐–—～〜…‥・%‰℃°"
)

#: 行末に置いてはいけない文字 (開き括弧、通貨記号など)。
NO_LINE_END = frozenset("([{（［｛〈《「『【〔〘〖¥￥$＄#＃")

# 両方に属する文字があると禁則処理が往復して収束しないため、重なりを禁じる。
assert not (NO_LINE_START & NO_LINE_END), "禁則文字集合が重複しています"

#: 単語として分割せずに保つ ASCII 文字 (URL やメールアドレスを壊さないため)。
_WORD_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789" "-_.+/:@#%&=?~'*"
)


@dataclass(frozen=True)
class TextStyle:
    """テキストの見た目。"""

    #: 基準となる字面の高さ (ピクセル)。全角 1 文字の幅とほぼ等しい。
    font_size: int = 24
    #: 倍率。``font_size * scale`` のサイズで描画する。
    scale: int = 1
    #: 太字 (1 段重いウェイトのフォントを使う)。
    bold: bool = False
    #: 下線を引く。
    underline: bool = False
    #: 揃え位置。
    align: Align = "left"
    #: 行送りの倍率 (字面の高さに対する比)。
    line_spacing: float = 1.25
    #: 白黒反転 (黒地に白抜き)。見出しに使う。
    invert: bool = False
    #: 使うフォントを明示する。``None`` なら候補から自動で選ぶ。
    #: 文字列やパスから作るには :func:`itpp068.fonts.font_spec` を使う。
    font: FontSpec | None = None

    def __post_init__(self) -> None:
        if self.font_size <= 0:
            raise ValueError(f"font_size は 1 以上でなければなりません: {self.font_size}")
        if not 1 <= self.scale <= 8:
            raise ValueError(f"scale は 1..8 の範囲でなければなりません: {self.scale}")
        if self.line_spacing <= 0:
            raise ValueError(
                f"line_spacing は 0 より大きくなければなりません: {self.line_spacing}"
            )
        if self.align not in ("left", "center", "right"):
            raise ValueError(f"align は 'left'/'center'/'right' のいずれかです: {self.align!r}")

    @property
    def pixel_size(self) -> int:
        """実際に描画するフォントサイズ。"""
        return self.font_size * self.scale


def _tokenize(paragraph: str) -> list[str]:
    """段落を折り返し候補の単位に分割する。

    ASCII の語 (URL を含む) は 1 トークンにまとめ、それ以外は 1 文字ずつにする。
    日本語は原則どこでも改行できるため、1 文字単位が自然な分割になる。
    """
    tokens: list[str] = []
    word: list[str] = []
    for char in paragraph:
        if char in _WORD_CHARS:
            word.append(char)
            continue
        if word:
            tokens.append("".join(word))
            word.clear()
        tokens.append(char)
    if word:
        tokens.append("".join(word))
    return tokens


def _split_to_fit(
    token: str, font: ImageFont.FreeTypeFont, max_width: float
) -> tuple[str, str]:
    """``token`` を、幅に収まる先頭部分と残りに分ける。

    文字幅は文字数に対して単調増加するため二分探索で求める。
    """
    low, high = 0, len(token)
    while low < high:
        mid = (low + high + 1) // 2
        if font.getlength(token[:mid]) <= max_width:
            low = mid
        else:
            high = mid - 1
    return token[:low], token[low:]


def _break_line(current: str, token: str) -> tuple[str, str]:
    """行を確定する際に、禁則処理で移動すべき文字を次行へ送る。

    ``token`` が行頭に置けない文字 (句読点・閉じ括弧など) のときは、確定行の末尾から
    文字を「追い出し」て次行の先頭に付ける。行末に置けない開き括弧も同様に次行へ送る。

    ぶら下げ (行末に押し込んで印字幅を超えさせる方式) は採らない。印字幅を超えた行は
    ラスタ化の際に silently 切り落とされ、文字が消えてしまうため。

    Args:
        current: 確定しようとしている行。
        token: 次行の先頭に来る予定のトークン。

    Returns:
        ``(確定する行, 次行の先頭に置く文字列)``。
    """
    carry = ""
    # 行頭禁則: 行頭に置けない文字が続く限り、直前の文字を道連れにする。
    # 道連れにした文字が行頭に置けるものになった時点で止めるため、必ず収束する。
    while token and token[0] in NO_LINE_START and len(current) > 1:
        carry = current[-1] + carry
        current = current[:-1]
        if carry[0] not in NO_LINE_START:
            break
    # 行末禁則: 開き括弧などが行末に残らないよう次行へ送る。
    while len(current) > 1 and current[-1] in NO_LINE_END:
        carry = current[-1] + carry
        current = current[:-1]
    return current, carry + token


def _wrap_paragraph(
    paragraph: str, font: ImageFont.FreeTypeFont, max_width: float
) -> list[str]:
    """1 段落を、禁則処理を効かせながら折り返す。"""
    lines: list[str] = []
    current = ""
    for token in _tokenize(paragraph):
        if not current and token.isspace():
            continue  # 行頭の空白は捨てる
        if font.getlength(current + token) <= max_width:
            current += token
            continue

        if token.isspace():
            # 空白位置での改行は、空白そのものを捨てる (禁則処理も不要)。
            if current:
                lines.append(current.rstrip())
                current = ""
            continue

        if current:
            settled, current = _break_line(current, token)
            if settled:
                lines.append(settled.rstrip())
        else:
            current = token

        # 追い出した文字を足した結果、あるいはトークン単独で幅を超える場合は
        # 文字単位で分割する。
        while font.getlength(current) > max_width:
            head, current = _split_to_fit(current, font, max_width)
            if not head:
                break  # 1 文字すら入らないほど幅が狭い
            lines.append(head)

    if current.rstrip():
        lines.append(current.rstrip())
    elif not lines:
        lines.append("")
    return lines


def wrap_text(
    text: str, font: ImageFont.FreeTypeFont, max_width: float
) -> list[str]:
    """テキストを ``max_width`` ピクセルに収まる行のリストへ折り返す。

    ``\\n`` は強制改行として扱う (意図された改行なので禁則処理は跨がない)。
    """
    if max_width <= 0:
        raise ValueError(f"max_width は 0 より大きくなければなりません: {max_width}")
    lines: list[str] = []
    for paragraph in text.split("\n"):
        if not paragraph:
            lines.append("")
            continue
        lines.extend(_wrap_paragraph(paragraph, font, max_width))
    return lines


def render_text(
    text: str,
    *,
    width: int = PRINT_WIDTH_DOTS,
    style: TextStyle | None = None,
) -> Image.Image:
    """テキストを組版してグレースケール画像 (モード ``"L"``) にする。

    Args:
        text: 印字する文字列。``\\n`` は改行。
        width: 組版幅 (ドット)。通常は印字幅 576。
        style: 見た目の指定。

    Returns:
        白地に黒字 (``invert`` 指定時は黒地に白字) の画像。
    """
    if width <= 0:
        raise ValueError(f"width は 1 以上でなければなりません: {width}")
    style = style or TextStyle()
    font = load_font(style.pixel_size, bold=style.bold, spec=style.font)
    lines = wrap_text(text, font, width)

    ascent, descent = font.getmetrics()
    glyph_height = ascent + descent
    line_height = max(1, round(glyph_height * style.line_spacing))
    underline_width = max(1, style.pixel_size // 12)
    # 下線が最終行からはみ出さないよう、必要なぶんだけ下に余白を足す。
    extra = underline_width + 2 if style.underline else 0
    height = line_height * len(lines) + extra

    background, foreground = (0, 255) if style.invert else (255, 0)
    image = Image.new("L", (width, height), background)
    draw = ImageDraw.Draw(image)
    top_offset = (line_height - glyph_height) // 2

    for index, line in enumerate(lines):
        if not line:
            continue
        line_width = draw.textlength(line, font=font)
        x = {
            "left": 0.0,
            "center": (width - line_width) / 2,
            "right": width - line_width,
        }[style.align]
        x = max(0.0, x)
        y = index * line_height + top_offset
        draw.text((x, y), line, font=font, fill=foreground, anchor="la")
        if style.underline:
            baseline = y + ascent + 1
            draw.line(
                [(x, baseline), (x + line_width, baseline)],
                fill=foreground,
                width=underline_width,
            )
    return image


def measure(text: str, *, width: int = PRINT_WIDTH_DOTS, style: TextStyle | None = None) -> int:
    """組版後の行数を返す (印字せずに分量を見積もりたいとき用)。"""
    style = style or TextStyle()
    font = load_font(style.pixel_size, bold=style.bold, spec=style.font)
    return len(wrap_text(text, font, width))
