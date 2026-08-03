"""QR コード・PDF417・1 次元バーコードのコマンド生成。

これらはプリンタ側がシンボルを生成するため、画像化せずネイティブコマンドで送る。
その方が高速で、読み取り精度も高い。

2 次元コードは ``GS ( k``、1 次元バーコードは ``GS k`` を使う。
"""

from __future__ import annotations

from typing import Literal

from .commands import GS
from .errors import BarcodeDataError

# --- QR コード ------------------------------------------------------------

#: QR の誤り訂正レベルと ``GS ( k`` のパラメータ値 (復元率)。
QR_ERROR_CORRECTION: dict[str, int] = {"L": 48, "M": 49, "Q": 50, "H": 51}

QRErrorCorrection = Literal["L", "M", "Q", "H"]
QRModel = Literal[1, 2]

#: ``GS ( k`` のデータ格納で指定できる ``(pL + pH * 256)`` の上限 (マニュアル記載)。
_QR_PARAM_LIMIT = 2710

#: 上記から関数コード 3 バイトを引いた、実データの上限バイト数。
QR_MAX_BYTES = _QR_PARAM_LIMIT - 3 - 1


def _gs_paren_k(cn: int, fn: int, params: bytes = b"") -> bytes:
    """``GS ( k pL pH cn fn <params>`` を組み立てる。"""
    body = bytes([cn, fn]) + params
    length = len(body)
    return bytes([GS, 0x28, 0x6B, length & 0xFF, length >> 8]) + body


def qr_code(
    data: str | bytes,
    *,
    size: int = 8,
    error_correction: QRErrorCorrection = "M",
    model: QRModel = 2,
    encoding: str = "utf-8",
) -> bytes:
    """QR コードを印字するコマンド列を返す。

    Args:
        data: 埋め込む内容。``str`` なら ``encoding`` でバイト列にする。
            日本語を含む場合、UTF-8 なら一般的なスマートフォンの読み取りアプリで復元できる。
        size: 1 モジュールのドット数 (1..16)。8 なら 1 モジュール = 8 ドット。
        error_correction: 誤り訂正レベル。L=7%, M=15%, Q=25%, H=30% の復元率。
        model: QR のモデル (1 または 2)。通常は 2。
        encoding: ``data`` が ``str`` のときの文字コード。

    Raises:
        BarcodeDataError: データが空、長すぎる、または引数が範囲外の場合。
    """
    if not 1 <= size <= 16:
        raise BarcodeDataError(f"size は 1..16 の範囲でなければなりません: {size}")
    if error_correction not in QR_ERROR_CORRECTION:
        raise BarcodeDataError(
            f"error_correction は L/M/Q/H のいずれかです: {error_correction!r}"
        )
    if model not in (1, 2):
        raise BarcodeDataError(f"model は 1 または 2 です: {model}")

    payload = data.encode(encoding) if isinstance(data, str) else bytes(data)
    if not payload:
        raise BarcodeDataError("QR コードに埋め込むデータが空です。")
    if len(payload) > QR_MAX_BYTES:
        raise BarcodeDataError(
            f"QR コードのデータが長すぎます ({len(payload)} バイト)。"
            f"上限は {QR_MAX_BYTES} バイトです。"
        )

    return b"".join(
        (
            _gs_paren_k(49, 65, bytes([49 if model == 1 else 50, 0])),  # モデル
            _gs_paren_k(49, 67, bytes([size])),  # モジュールサイズ
            _gs_paren_k(49, 69, bytes([QR_ERROR_CORRECTION[error_correction]])),  # 誤り訂正
            _gs_paren_k(49, 80, b"\x30" + payload),  # データ格納
            _gs_paren_k(49, 81, b"\x30"),  # 印字
        )
    )


# --- PDF417 ---------------------------------------------------------------


def pdf417(
    data: str | bytes,
    *,
    columns: int = 0,
    rows: int = 0,
    module_width: int = 3,
    module_height: int = 3,
    error_correction: int = 1,
    truncated: bool = False,
    encoding: str = "utf-8",
) -> bytes:
    """PDF417 を印字するコマンド列を返す。

    Args:
        data: 埋め込む内容。
        columns: 桁数 (0=自動, 1..30)。
        rows: 行数 (0=自動, 3..90)。
        module_width: 1 モジュールの幅 (2..8 ドット)。
        module_height: モジュールの高さ倍率 (2..8)。
        error_correction: 誤り訂正レベル (0..8)。
        truncated: ``True`` で右側の停止パターンを省いた短縮形にする。
        encoding: ``data`` が ``str`` のときの文字コード。

    Raises:
        BarcodeDataError: 引数が範囲外、またはデータが空/長すぎる場合。
    """
    if not 0 <= columns <= 30:
        raise BarcodeDataError(f"columns は 0..30 の範囲でなければなりません: {columns}")
    if rows != 0 and not 3 <= rows <= 90:
        raise BarcodeDataError(f"rows は 0 または 3..90 でなければなりません: {rows}")
    if not 2 <= module_width <= 8:
        raise BarcodeDataError(
            f"module_width は 2..8 の範囲でなければなりません: {module_width}"
        )
    if not 2 <= module_height <= 8:
        raise BarcodeDataError(
            f"module_height は 2..8 の範囲でなければなりません: {module_height}"
        )
    if not 0 <= error_correction <= 8:
        raise BarcodeDataError(
            f"error_correction は 0..8 の範囲でなければなりません: {error_correction}"
        )

    payload = data.encode(encoding) if isinstance(data, str) else bytes(data)
    if not payload:
        raise BarcodeDataError("PDF417 に埋め込むデータが空です。")
    if len(payload) > QR_MAX_BYTES:
        raise BarcodeDataError(
            f"PDF417 のデータが長すぎます ({len(payload)} バイト)。"
            f"上限は {QR_MAX_BYTES} バイトです。"
        )

    return b"".join(
        (
            _gs_paren_k(48, 65, bytes([columns])),
            _gs_paren_k(48, 66, bytes([rows])),
            _gs_paren_k(48, 67, bytes([module_width])),
            _gs_paren_k(48, 68, bytes([module_height])),
            _gs_paren_k(48, 69, bytes([49, error_correction])),
            _gs_paren_k(48, 70, bytes([int(truncated)])),
            _gs_paren_k(48, 80, b"\x30" + payload),
            _gs_paren_k(48, 81, b"\x30"),
        )
    )


# --- 1 次元バーコード -----------------------------------------------------

BarcodeKind = Literal[
    "upca", "upce", "jan13", "ean13", "jan8", "ean8", "code39", "itf", "codabar",
    "code93", "code128",
]
HriPosition = Literal["none", "above", "below", "both"]

#: ``GS k m`` の m 値 (長さ指定つきの 65..73 系を使う)。
_BARCODE_KIND: dict[str, int] = {
    "upca": 65,
    "upce": 66,
    "jan13": 67,
    "ean13": 67,
    "jan8": 68,
    "ean8": 68,
    "code39": 69,
    "itf": 70,
    "codabar": 71,
    "code93": 72,
    "code128": 73,
}

_HRI_POSITION: dict[str, int] = {"none": 0, "above": 1, "below": 2, "both": 3}

#: 対応している 1 次元バーコードの種別名。
BARCODE_KINDS: tuple[str, ...] = tuple(sorted(_BARCODE_KIND))

#: 対応している HRI (人間可読文字) の表示位置。
HRI_POSITIONS: tuple[str, ...] = ("none", "above", "below", "both")

_CODE39_CHARS = frozenset("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ -$%+./")
_CODABAR_CHARS = frozenset("0123456789$+-./:")
_CODABAR_GUARDS = frozenset("ABCD")


def ean_check_digit(digits: str) -> str:
    """EAN/JAN/UPC のモジュラス 10 チェックディジットを計算する。

    Args:
        digits: チェックディジットを除いた数字列。

    Returns:
        チェックディジット 1 文字。
    """
    if not digits.isdigit():
        raise BarcodeDataError(f"数字のみで指定してください: {digits!r}")
    # 右端から数えて奇数番目を 3 倍する。
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return str((10 - total % 10) % 10)


def _normalize_fixed_length(data: str, kind: str, without: int, full: int) -> str:
    """固定長バーコードの桁数を検証し、必要ならチェックディジットを補う。"""
    if not data.isdigit():
        raise BarcodeDataError(f"{kind} は数字のみで指定してください: {data!r}")
    if len(data) == without:
        return data + ean_check_digit(data)
    if len(data) == full:
        expected = ean_check_digit(data[:-1])
        if data[-1] != expected:
            raise BarcodeDataError(
                f"{kind} のチェックディジットが不正です。"
                f"期待値 {expected} に対して {data[-1]} が指定されています。"
            )
        return data
    raise BarcodeDataError(
        f"{kind} は {without} 桁 (チェックディジット省略) または {full} 桁で指定してください。"
        f"指定されたのは {len(data)} 桁です。"
    )


def normalize_barcode_data(data: str, kind: BarcodeKind) -> str:
    """バーコード種別ごとにデータを検証・正規化する。

    固定長の種別ではチェックディジットを自動計算して補う。

    Raises:
        BarcodeDataError: データがその種別の仕様を満たさない場合。
    """
    if kind not in _BARCODE_KIND:
        raise BarcodeDataError(
            f"未対応のバーコード種別です: {kind!r} "
            f"(対応: {', '.join(sorted(_BARCODE_KIND))})"
        )
    if not data:
        raise BarcodeDataError("バーコードのデータが空です。")

    match kind:
        case "jan13" | "ean13":
            return _normalize_fixed_length(data, kind, 12, 13)
        case "jan8" | "ean8":
            return _normalize_fixed_length(data, kind, 7, 8)
        case "upca":
            return _normalize_fixed_length(data, kind, 11, 12)
        case "upce":
            if not data.isdigit() or len(data) not in (6, 7, 8, 11, 12):
                raise BarcodeDataError(
                    f"upce は 6/7/8/11/12 桁の数字で指定してください: {data!r}"
                )
            return data
        case "code39":
            stripped = data.strip("*")
            invalid = set(stripped) - _CODE39_CHARS
            if invalid:
                raise BarcodeDataError(
                    f"code39 で使えない文字が含まれています: {''.join(sorted(invalid))!r}"
                )
            return stripped
        case "itf":
            if not data.isdigit():
                raise BarcodeDataError(f"itf は数字のみで指定してください: {data!r}")
            if len(data) % 2:
                raise BarcodeDataError(
                    f"itf は偶数桁でなければなりません: {len(data)} 桁が指定されました。"
                )
            return data
        case "codabar":
            if len(data) < 3 or data[0] not in _CODABAR_GUARDS or data[-1] not in _CODABAR_GUARDS:
                raise BarcodeDataError(
                    "codabar は A/B/C/D のいずれかで始まり、同じく A/B/C/D で終わる必要があります: "
                    f"{data!r}"
                )
            invalid = set(data[1:-1]) - _CODABAR_CHARS
            if invalid:
                raise BarcodeDataError(
                    f"codabar で使えない文字が含まれています: {''.join(sorted(invalid))!r}"
                )
            return data
        case "code93":
            if not data.isascii():
                raise BarcodeDataError(f"code93 は ASCII のみ扱えます: {data!r}")
            return data
        case "code128":
            if not data.isascii():
                raise BarcodeDataError(f"code128 は ASCII のみ扱えます: {data!r}")
            # コードセット指定が無ければ、可変長文字列に適した Code B を補う。
            return data if data.startswith("{") else "{B" + data
        case _:  # pragma: no cover - 上の存在確認で弾かれる
            raise BarcodeDataError(f"未対応のバーコード種別です: {kind!r}")


def barcode(
    data: str,
    *,
    kind: BarcodeKind = "code128",
    height: int = 80,
    module_width: int = 3,
    hri: HriPosition = "below",
    hri_font_b: bool = False,
) -> bytes:
    """1 次元バーコードを印字するコマンド列を返す。

    Args:
        data: バーコードの内容。固定長の種別ではチェックディジットを自動計算する。
        kind: バーコードの種別。
        height: バーコードの高さ (1..255 ドット)。
        module_width: 細バーの幅 (2..6 ドット)。
        hri: 数字などの人間可読文字 (HRI) の表示位置。
        hri_font_b: HRI に小さいフォント B を使う。

    Raises:
        BarcodeDataError: データが不正、または引数が範囲外の場合。
    """
    if not 1 <= height <= 255:
        raise BarcodeDataError(f"height は 1..255 の範囲でなければなりません: {height}")
    if not 2 <= module_width <= 6:
        raise BarcodeDataError(
            f"module_width は 2..6 の範囲でなければなりません: {module_width}"
        )
    if hri not in _HRI_POSITION:
        raise BarcodeDataError(
            f"hri は 'none'/'above'/'below'/'both' のいずれかです: {hri!r}"
        )

    normalized = normalize_barcode_data(data, kind)
    encoded = normalized.encode("ascii")
    if len(encoded) > 255:
        raise BarcodeDataError(
            f"バーコードのデータが長すぎます ({len(encoded)} 文字)。上限は 255 文字です。"
        )

    return b"".join(
        (
            bytes([GS, 0x68, height]),  # GS h  高さ
            bytes([GS, 0x77, module_width]),  # GS w  モジュール幅
            bytes([GS, 0x48, _HRI_POSITION[hri]]),  # GS H  HRI 位置
            bytes([GS, 0x66, int(hri_font_b)]),  # GS f  HRI フォント
            bytes([GS, 0x6B, _BARCODE_KIND[kind], len(encoded)]) + encoded,  # GS k
        )
    )
