"""Ex-Luck math: how much of a Solana pool's fee yield survives removing its luckiest days.

Pure functions, no I/O, so every number in the report can be checked by hand.

Definitions (all per pool, over a window of complete UTC days):
  daily_fee_usd[d]  = volume_usd[d] * lp_fee_rate
  headline_apr      = volume_24h_usd * lp_fee_rate / reserve_usd * 365
                      (what most dashboards show: one day, annualised)
  mean_apr          = mean(daily_fee_usd) / reserve_usd * 365
  exluck_apr        = mean(daily_fee_usd without the top-K days) / reserve_usd * 365
  luck_share        = sum(top-K daily fees) / sum(all daily fees)
  luck_multiple     = headline_apr / exluck_apr
  full_range_il     = impermanent loss of a 50/50 full-range position for the
                      window's price move (a lower bound for concentrated ranges)

Known limitation, shown next to every result: CoinGecko gives current reserve, not
reserve history, so the denominator is today's TVL for every day in the window.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from typing import Optional, Sequence

DEFAULT_TOP_K = 3
SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class DailyBar:
    ts: int          # UTC day start, unix seconds
    open: float
    close: float
    volume_usd: float


@dataclass(frozen=True)
class ExLuckResult:
    days: int
    top_k: int
    total_volume_usd: float
    lp_fee_rate: Optional[float]
    headline_apr: Optional[float]
    mean_apr: Optional[float]
    exluck_apr: Optional[float]
    luck_share: float
    luck_multiple: Optional[float]
    mean_turnover: float      # mean daily volume / reserve
    exluck_turnover: float    # same, without the top-K volume days
    price_change: float       # close_last / open_first - 1
    full_range_il: float
    lucky_days: tuple         # ts of the top-K days

    def to_dict(self) -> dict:
        return asdict(self)


def complete_days(bars: Sequence[DailyBar], now_ts: int) -> list:
    """Drop the current, still-open UTC day and sort oldest first."""
    today_start = now_ts - now_ts % SECONDS_PER_DAY
    return sorted((b for b in bars if b.ts < today_start), key=lambda b: b.ts)


def full_range_il(price_ratio: float) -> float:
    """IL of a 50/50 constant-product position vs holding, for price ratio r (>0)."""
    if price_ratio <= 0:
        raise ValueError("price ratio must be positive")
    return 2 * math.sqrt(price_ratio) / (1 + price_ratio) - 1


def ex_luck(
    bars: Sequence[DailyBar],
    reserve_usd: float,
    volume_24h_usd: float,
    lp_fee_rate: Optional[float],
    top_k: int = DEFAULT_TOP_K,
) -> ExLuckResult:
    """Compute Ex-Luck metrics. `bars` must be complete days only (see complete_days)."""
    if reserve_usd <= 0:
        raise ValueError("reserve must be positive")
    if len(bars) <= top_k:
        raise ValueError(f"need more than {top_k} complete days, got {len(bars)}")

    vols = [max(b.volume_usd, 0.0) for b in bars]
    order = sorted(range(len(vols)), key=lambda i: vols[i], reverse=True)
    lucky = set(order[:top_k])
    rest = [v for i, v in enumerate(vols) if i not in lucky]

    total = sum(vols)
    luck_share = (sum(vols[i] for i in lucky) / total) if total > 0 else 0.0
    mean_turn = (total / len(vols)) / reserve_usd
    exl_turn = (sum(rest) / len(rest)) / reserve_usd

    headline = mean_apr = exl_apr = multiple = None
    if lp_fee_rate is not None:
        headline = volume_24h_usd * lp_fee_rate / reserve_usd * 365
        mean_apr = mean_turn * lp_fee_rate * 365
        exl_apr = exl_turn * lp_fee_rate * 365
        multiple = (headline / exl_apr) if exl_apr > 0 else None

    first_open, last_close = bars[0].open, bars[-1].close
    price_ratio = last_close / first_open if first_open > 0 else 1.0
    return ExLuckResult(
        days=len(bars),
        top_k=top_k,
        total_volume_usd=total,
        lp_fee_rate=lp_fee_rate,
        headline_apr=headline,
        mean_apr=mean_apr,
        exluck_apr=exl_apr,
        luck_share=luck_share,
        luck_multiple=multiple,
        mean_turnover=mean_turn,
        exluck_turnover=exl_turn,
        price_change=price_ratio - 1,
        full_range_il=full_range_il(price_ratio),
        lucky_days=tuple(sorted(bars[i].ts for i in lucky)),
    )
