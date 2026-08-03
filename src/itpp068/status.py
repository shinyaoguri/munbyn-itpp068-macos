"""プリンタのステータス取得とデコード。

``DLE EOT n`` はリアルタイムステータスで、印字バッファの状態に関わらず即座に
1 バイトの応答を返す。応答を読むには双方向のトランスポート (USB) が必要。

実機 (ITPP068、正常時) の応答例::

    DLE EOT 1 -> 0x16  0b00010110
    DLE EOT 2 -> 0x12  0b00010010
    DLE EOT 3 -> 0x12  0b00010010
    DLE EOT 4 -> 0x12  0b00010010

固定ビット (bit0=0, bit1=1, bit4=1, bit7=0) を検査することで、応答が
ステータスバイトであることを確かめられる。
"""

from __future__ import annotations

from dataclasses import dataclass

from .commands import real_time_status
from .errors import TransportError
from .transport import Transport

#: ステータスバイトで常に 0 になるビット。
_FIXED_ZERO = 0b1000_0001

#: ステータスバイトで常に 1 になるビット。
_FIXED_ONE = 0b0001_0010


def is_status_byte(value: int) -> bool:
    """1 バイトがステータスバイトの固定ビットパターンを満たすか。"""
    return (value & _FIXED_ZERO) == 0 and (value & _FIXED_ONE) == _FIXED_ONE


@dataclass(frozen=True)
class PrinterStatus:
    """``DLE EOT 1..4`` から復元したプリンタの状態。"""

    #: オンライン (印字可能)。``False`` なら何らかの理由で停止している。
    online: bool
    #: 用紙カバーが開いている。
    cover_open: bool
    #: 用紙がある。``False`` なら用紙切れで印字が止まっている。
    paper_present: bool
    #: 用紙残量が少ない (ニアエンド)。
    paper_near_end: bool
    #: FEED ボタンによる紙送り中。
    feeding_by_button: bool
    #: オートカッターのエラー。
    cutter_error: bool
    #: 復帰不能なエラー (電源の入れ直しが必要)。
    unrecoverable_error: bool
    #: 自動復帰しうるエラー (ヘッド過熱など)。
    recoverable_error: bool
    #: ドロアキックコネクタ 3 番ピンが HIGH。
    #: キャッシュドロアが開いている場合と、そもそも未接続の場合の両方でこうなる。
    drawer_kick_pin_high: bool
    #: 生のステータスバイト (``{1: 0x16, 2: 0x12, ...}``)。
    raw: dict[int, int]

    @property
    def ready(self) -> bool:
        """今すぐ印字できる状態か。"""
        return (
            self.online
            and self.paper_present
            and not self.cover_open
            and not self.cutter_error
            and not self.unrecoverable_error
            and not self.recoverable_error
        )

    def problems(self) -> list[str]:
        """印字を妨げている要因を日本語で列挙する (無ければ空リスト)。"""
        issues: list[str] = []
        if self.cover_open:
            issues.append("カバーが開いています")
        if not self.paper_present:
            issues.append("用紙がありません")
        if self.cutter_error:
            issues.append("オートカッターがエラー状態です")
        if self.unrecoverable_error:
            issues.append("復帰不能なエラーです (電源を入れ直してください)")
        if self.recoverable_error:
            issues.append("自動復帰しうるエラーです (ヘッド過熱など)")
        if not self.online and not issues:
            issues.append("オフラインです")
        return issues

    def describe(self) -> str:
        """人間向けの 1 行サマリ。"""
        if self.ready:
            note = " / 用紙残量わずか" if self.paper_near_end else ""
            return f"印字可能{note}"
        return " / ".join(self.problems()) or "状態不明"


def decode(responses: dict[int, int]) -> PrinterStatus:
    """``DLE EOT 1..4`` の応答バイトから :class:`PrinterStatus` を組み立てる。

    Args:
        responses: ``{1: 0x16, 2: 0x12, 3: 0x12, 4: 0x12}`` のような対応表。
            欠けている項目は「異常なし」として扱う。
    """
    printer = responses.get(1, _FIXED_ONE)
    offline = responses.get(2, _FIXED_ONE)
    error = responses.get(3, _FIXED_ONE)
    paper = responses.get(4, _FIXED_ONE)

    return PrinterStatus(
        online=not (printer & 0b0000_1000),
        drawer_kick_pin_high=bool(printer & 0b0000_0100),
        cover_open=bool(offline & 0b0000_0100),
        feeding_by_button=bool(offline & 0b0000_1000),
        # 用紙切れは DLE EOT 2 の bit5 (印字停止) と DLE EOT 4 の bit5/6 の双方に現れる。
        # DLE EOT 4 の bit2/3 (ニアエンド) と bit5/6 (用紙切れ) は、
        # いずれも「2 ビットとも 1」で成立する仕様のため、両方揃った場合のみ真とする。
        paper_present=not (offline & 0b0010_0000) and (paper & 0b0110_0000) != 0b0110_0000,
        paper_near_end=(paper & 0b0000_1100) == 0b0000_1100,
        cutter_error=bool(error & 0b0000_1000),
        unrecoverable_error=bool(error & 0b0010_0000),
        recoverable_error=bool(error & 0b0100_0000),
        raw=dict(responses),
    )


def query(transport: Transport, *, timeout_ms: int = 2000) -> PrinterStatus:
    """トランスポート経由でプリンタの状態を問い合わせる。

    Raises:
        NotBidirectionalError: 片方向のトランスポート (CUPS raw など) の場合。
        TransportError: 応答が読めない、またはステータスバイトとして解釈できない場合。
    """
    responses: dict[int, int] = {}
    for kind in (1, 2, 3, 4):
        transport.write(real_time_status(kind))
        transport.flush()
        data = transport.read(1, timeout_ms=timeout_ms)
        if not data:
            raise TransportError(f"DLE EOT {kind} に対する応答がありません。")
        value = data[0]
        if not is_status_byte(value):
            raise TransportError(
                f"DLE EOT {kind} の応答がステータスバイトとして不正です: 0x{value:02x}"
            )
        responses[kind] = value
    return decode(responses)
