"""テスト共通のフィクスチャ。"""

from __future__ import annotations

import pytest

from itpp068 import FakeTransport, Printer


@pytest.fixture
def transport() -> FakeTransport:
    """書き込まれたバイト列を記録するトランスポート。"""
    return FakeTransport()


@pytest.fixture
def printer(transport: FakeTransport) -> Printer:
    """``FakeTransport`` に繋がった、初期化コマンドを送っていないプリンタ。"""
    return Printer(transport)
