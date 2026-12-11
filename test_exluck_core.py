import struct

import pytest

from exluck_core import DailyBar, complete_days, ex_luck, full_range_il
from solana_fees import b58encode, decode_raydium_amm_config, decode_whirlpool

DAY = 86_400


def bars(vols, start=1_796_000_000 - 1_796_000_000 % DAY):
    return [DailyBar(start + i * DAY, 100.0, 100.0, v) for i, v in enumerate(vols)]


def test_flat_volume_has_no_luck():
    r = ex_luck(bars([1_000] * 30), reserve_usd=10_000, volume_24h_usd=1_000, lp_fee_rate=0.003)
    assert r.headline_apr == pytest.approx(1_000 * 0.003 / 10_000 * 365)
    assert r.exluck_apr == pytest.approx(r.headline_apr)
    assert r.luck_multiple == pytest.approx(1.0)
    assert r.luck_share == pytest.approx(3 / 30)


def test_three_spikes_are_removed():
    vols = [100] * 27 + [10_000, 20_000, 30_000]
    r = ex_luck(bars(vols), reserve_usd=1_000, volume_24h_usd=30_000, lp_fee_rate=0.001)
    assert r.exluck_turnover == pytest.approx(0.1)
    assert r.exluck_apr == pytest.approx(0.1 * 0.001 * 365)
    assert r.luck_share == pytest.approx(60_000 / 62_700)
    assert r.luck_multiple == pytest.approx(300.0)
    assert len(r.lucky_days) == 3


def test_unknown_fee_reports_turnover_only():
    r = ex_luck(bars([5] * 10), reserve_usd=10, volume_24h_usd=5, lp_fee_rate=None)
    assert r.headline_apr is None and r.exluck_apr is None and r.luck_multiple is None
    assert r.exluck_turnover == pytest.approx(0.5)


def test_needs_more_days_than_top_k():
    with pytest.raises(ValueError):
        ex_luck(bars([1, 2, 3]), 10, 1, 0.001)


def test_complete_days_drops_open_day():
    b = bars([1, 2, 3])
    now = b[-1].ts + 3_600
    assert [x.volume_usd for x in complete_days(list(reversed(b)), now)] == [1, 2]


def test_full_range_il():
    assert full_range_il(1.0) == 0
    assert full_range_il(4.0) == pytest.approx(2 * 2 / 5 - 1)
    assert full_range_il(0.25) == pytest.approx(full_range_il(4.0))


def test_whirlpool_decode():
    data = bytearray(64)
    struct.pack_into("<HH", data, 45, 400, 1300)
    swap, lp = decode_whirlpool(bytes(data))
    assert swap == pytest.approx(0.0004)
    assert lp == pytest.approx(0.0004 * 0.87)


def test_raydium_amm_config_decode():
    data = bytearray(64)
    struct.pack_into("<II", data, 43, 120_000, 400)
    struct.pack_into("<I", data, 53, 40_000)
    swap, lp = decode_raydium_amm_config(bytes(data))
    assert swap == pytest.approx(0.0004)
    assert lp == pytest.approx(0.0004 * 0.84)


def test_b58_roundtrip_known_key():
    # System program id is 32 zero bytes
    assert b58encode(bytes(32)) == "1" * 32
    assert b58encode(b"\x00\x01") == "12"
    assert b58encode((58).to_bytes(1, "big")) == "21"
