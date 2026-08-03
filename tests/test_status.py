"""プリンタステータスのデコードと問い合わせのテスト。

期待値は実機 (ITPP068) から読み取った応答を基準にしている。
"""

from __future__ import annotations

import pytest

from itpp068 import FakeTransport, status
from itpp068.errors import NotBidirectionalError, TransportError
from itpp068.transport import CupsRawTransport

#: 実機で正常時に得られた応答。
HEALTHY = {1: 0x16, 2: 0x12, 3: 0x12, 4: 0x12}

#: 固定ビットだけが立った、異常なしのステータスバイト。
CLEAR = 0x12


class TestIsStatusByte:
    def test_accepts_real_device_responses(self) -> None:
        assert all(status.is_status_byte(v) for v in HEALTHY.values())

    @pytest.mark.parametrize("value", [0x00, 0xFF, 0x13, 0x92])
    def test_rejects_bytes_violating_fixed_bits(self, value: int) -> None:
        assert not status.is_status_byte(value)


class TestDecode:
    def test_healthy_printer_is_ready(self) -> None:
        state = status.decode(HEALTHY)
        assert state.ready
        assert state.online
        assert state.paper_present
        assert not state.cover_open
        assert state.problems() == []

    def test_real_device_reports_drawer_pin_high(self) -> None:
        # ドロア未接続でもピン 3 は HIGH になるため、印字可否には影響させない。
        state = status.decode(HEALTHY)
        assert state.drawer_kick_pin_high
        assert state.ready

    def test_offline_bit(self) -> None:
        state = status.decode({**HEALTHY, 1: CLEAR | 0b0000_1000})
        assert not state.online
        assert not state.ready

    def test_cover_open(self) -> None:
        state = status.decode({**HEALTHY, 2: CLEAR | 0b0000_0100})
        assert state.cover_open
        assert "カバーが開いています" in state.problems()

    def test_paper_end_from_offline_status(self) -> None:
        state = status.decode({**HEALTHY, 2: CLEAR | 0b0010_0000})
        assert not state.paper_present
        assert "用紙がありません" in state.problems()

    def test_paper_end_requires_both_bits_in_roll_status(self) -> None:
        # bit5/6 が揃って初めて用紙切れ。片方だけでは用紙ありと判断する。
        assert status.decode({**HEALTHY, 4: CLEAR | 0b0010_0000}).paper_present
        assert not status.decode({**HEALTHY, 4: CLEAR | 0b0110_0000}).paper_present

    def test_paper_near_end_requires_both_bits(self) -> None:
        assert not status.decode({**HEALTHY, 4: CLEAR | 0b0000_0100}).paper_near_end
        assert status.decode({**HEALTHY, 4: CLEAR | 0b0000_1100}).paper_near_end

    def test_near_end_does_not_block_printing(self) -> None:
        state = status.decode({**HEALTHY, 4: CLEAR | 0b0000_1100})
        assert state.ready
        assert "残量" in state.describe()

    def test_cutter_error(self) -> None:
        state = status.decode({**HEALTHY, 3: CLEAR | 0b0000_1000})
        assert state.cutter_error
        assert not state.ready

    def test_unrecoverable_error(self) -> None:
        state = status.decode({**HEALTHY, 3: CLEAR | 0b0010_0000})
        assert state.unrecoverable_error
        assert not state.ready

    def test_recoverable_error(self) -> None:
        state = status.decode({**HEALTHY, 3: CLEAR | 0b0100_0000})
        assert state.recoverable_error
        assert not state.ready

    def test_feeding_by_button(self) -> None:
        assert status.decode({**HEALTHY, 2: CLEAR | 0b0000_1000}).feeding_by_button

    def test_missing_responses_are_treated_as_normal(self) -> None:
        assert status.decode({}).ready

    def test_raw_bytes_are_preserved(self) -> None:
        assert status.decode(HEALTHY).raw == HEALTHY

    def test_describe_lists_every_problem(self) -> None:
        state = status.decode(
            {1: CLEAR | 0b0000_1000, 2: CLEAR | 0b0000_0100, 3: CLEAR | 0b0000_1000, 4: CLEAR}
        )
        described = state.describe()
        assert "カバー" in described
        assert "カッター" in described


class TestQuery:
    def test_sends_all_four_requests_and_decodes(self) -> None:
        transport = FakeTransport(responses=[bytes([HEALTHY[n]]) for n in (1, 2, 3, 4)])
        state = status.query(transport)
        assert transport.data == b"\x10\x04\x01\x10\x04\x02\x10\x04\x03\x10\x04\x04"
        assert state.raw == HEALTHY
        assert state.ready

    def test_rejects_response_that_is_not_a_status_byte(self) -> None:
        transport = FakeTransport(responses=[b"\xff"])
        with pytest.raises(TransportError, match="不正"):
            status.query(transport)

    def test_reports_missing_response(self) -> None:
        transport = FakeTransport(responses=[b""])
        with pytest.raises(TransportError, match="応答がありません"):
            status.query(transport)

    def test_one_way_transport_is_rejected(self) -> None:
        # 片方向のトランスポートは read の時点で弾かれる。
        # CupsRawTransport を query に渡すと lp が実際に起動してしまうため、
        # ここでは read を直接呼んで確かめる。
        with pytest.raises(NotBidirectionalError, match="片方向"):
            CupsRawTransport("dummy-queue").read(1)
