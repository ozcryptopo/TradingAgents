"""Performance statistics for a series of daily net returns."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import pandas as pd


def periods_per_year(index: pd.DatetimeIndex) -> int:
    """365 for a calendar that trades on weekends (crypto), 252 otherwise."""
    return 365 if (pd.DatetimeIndex(index).dayofweek >= 5).any() else 252


@dataclass
class Metrics:
    start: str
    end: str
    days: int
    total_return: float
    cagr: float
    volatility: float
    sharpe: float
    sortino: float
    max_drawdown: float
    max_drawdown_days: int
    calmar: float
    exposure: float
    turnover: float
    trades: int
    positive_months: float
    worst_day: float

    def as_dict(self) -> dict:
        return asdict(self)


def _drawdown(equity: pd.Series) -> tuple[float, int]:
    """Deepest fall from a peak, and the longest stretch in calendar days below one."""
    peak = equity.cummax()
    depth = float((equity / peak - 1).min())
    longest, since = 0, None
    for date, below in (equity < peak).items():
        if below and since is None:
            since = date
        elif not below and since is not None:
            longest = max(longest, (date - since).days)
            since = None
    if since is not None:
        longest = max(longest, (equity.index[-1] - since).days)
    return depth, longest


def compute_metrics(
    returns: pd.Series,
    ppy: int,
    exposure: pd.Series | None = None,
    turnover: pd.Series | None = None,
    trades: int = 0,
) -> Metrics:
    """Statistics for daily net returns, with a risk-free rate of zero."""
    returns = returns.dropna()
    if returns.empty:
        raise ValueError("no returns to measure")
    equity = (1 + returns).cumprod()
    years = len(returns) / ppy
    total = float(equity.iloc[-1] - 1)
    cagr = (1 + total) ** (1 / years) - 1 if years > 0 and total > -1 else -1.0
    std = float(returns.std())
    vol = std * math.sqrt(ppy)
    sharpe = float(returns.mean()) / std * math.sqrt(ppy) if std > 0 else 0.0
    downside = float(returns.clip(upper=0).pow(2).mean()) ** 0.5
    sortino = float(returns.mean()) / downside * math.sqrt(ppy) if downside > 0 else 0.0
    depth, depth_days = _drawdown(equity)
    monthly = (1 + returns).groupby(returns.index.to_period("M")).prod() - 1
    return Metrics(
        start=returns.index[0].strftime("%Y-%m-%d"),
        end=returns.index[-1].strftime("%Y-%m-%d"),
        days=len(returns),
        total_return=total,
        cagr=cagr,
        volatility=vol,
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=depth,
        max_drawdown_days=depth_days,
        calmar=cagr / abs(depth) if depth < 0 else 0.0,
        exposure=float(exposure.loc[returns.index].mean()) if exposure is not None else 1.0,
        turnover=float(turnover.loc[returns.index].sum()) / years if turnover is not None and years > 0 else 0.0,
        trades=trades,
        positive_months=float((monthly > 0).mean()),
        worst_day=float(returns.min()),
    )


def yearly_returns(returns: pd.Series) -> pd.Series:
    """Compounded return of each calendar year."""
    return (1 + returns).groupby(returns.index.year).prod() - 1
