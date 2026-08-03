"""本パッケージが送出する例外。"""

from __future__ import annotations


class ITPP068Error(Exception):
    """本パッケージの全例外の基底。"""


class DeviceNotFoundError(ITPP068Error):
    """対象のプリンタが見つからなかった。"""


class TransportError(ITPP068Error):
    """トランスポート層の入出力に失敗した。"""


class NotBidirectionalError(TransportError):
    """双方向通信を必要とする操作を、片方向のトランスポートに要求した。

    CUPS の raw キュー経由ではプリンタからの応答を読み取れないため、
    ステータス問い合わせなどはこの例外になる。
    """


class FontNotFoundError(ITPP068Error):
    """日本語を描画できるフォントが見つからなかった。"""


class BarcodeDataError(ITPP068Error, ValueError):
    """バーコード/QR のデータが、その種別の仕様を満たしていない。"""


class ImageError(ITPP068Error, ValueError):
    """画像を印字可能な形に変換できなかった。"""
