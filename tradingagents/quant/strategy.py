"""Target weights for a volatility-targeted trend-following strategy.

A weight decided from the close of day t is held over day t+1: the engine
applies the shift, so nothing here may read a price after the row it fills.
Every rolling window is trailing, which keeps the weights free of look-ahead.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class TrendParams:
    """The strategy's rules, all of them.

    lookback:     days in the moving average; long when the close is above it.
    vol_target:   annualized volatility the whole book aims for (0.20 = 20%).
    vol_window:   days of returns behind each asset's volatility estimate.
    max_gross:    cap on the sum of weights; 1.0 means no leverage.
    """

    lookback: int = 100
    vol_target: float = 0.20
    vol_window: int = 30
    max_gross: float = 1.0

    def __post_init__(self):
        if self.lookback < 2:
            raise ValueError("lookback must be at least 2 days")
        if self.vol_window < 2:
            raise ValueError("vol_window must be at least 2 days")
        if self.vol_target <= 0:
            raise ValueError("vol_target must be positive")
        if self.max_gross <= 0:
            raise ValueError("max_gross must be positive")


def trend_weights(closes: pd.DataFrame, params: TrendParams, ppy: int) -> pd.DataFrame:
    """Long-or-cash weights per asset, sized to an equal share of the vol target.

    Each of the n assets gets vol_target / n of risk while its trend is up, so
    one asset going wild cannot take over the book. The per-asset budget ignores
    diversification between assets, which keeps realized volatility at or below
    the target rather than above it. The book is then scaled down, never up,
    to respect ``max_gross``.
    """
    sma = closes.rolling(params.lookback, min_periods=params.lookback).mean()
    in_trend = (closes > sma) & sma.notna()

    returns = closes.pct_change(fill_method=None)
    vol = returns.rolling(params.vol_window, min_periods=params.vol_window).std() * math.sqrt(ppy)
    budget = params.vol_target / closes.shape[1]
    raw = (budget / vol).where(in_trend & (vol > 0), 0.0).fillna(0.0)

    gross = raw.sum(axis=1)
    scale = (params.max_gross / gross).clip(upper=1.0).where(gross > 0, 0.0)
    return raw.mul(scale, axis=0)


def buy_and_hold_weights(closes: pd.DataFrame) -> pd.DataFrame:
    """Equal weights in every asset from its first price on, rebalanced only by the band."""
    listed = closes.notna()
    count = listed.sum(axis=1).replace(0, 1)
    return listed.astype(float).div(count, axis=0)
