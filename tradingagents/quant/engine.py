"""A daily portfolio simulator: drift, a rebalance band, and trading costs.

Each day t:
1. The book earns day t's return on the weights it carried out of day t-1,
   and those weights drift with the prices.
2. At day t's close it trades toward day t's target weights. A position moves
   only when it is further than ``band`` from its target, which keeps small
   volatility wiggles from paying fees every day.
3. Every unit of traded weight costs ``fee_bps + slippage_bps``.

So a target computed from day t's close first earns on day t+1: no strategy
can trade on a price before it exists. Cash earns nothing and there is no
borrowing, so a gross weight above 1 is not financed; keep ``max_gross`` at 1.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class SimulationResult:
    returns: pd.Series      # daily net return of the book
    weights: pd.DataFrame   # weights held after each day's trades
    turnover: pd.Series     # traded weight each day
    costs: pd.Series        # cost charged each day, as a fraction of equity
    trades: int             # entries and exits across all assets (rebalances not counted)

    @property
    def equity(self) -> pd.Series:
        return (1 + self.returns).cumprod()

    @property
    def exposure(self) -> pd.Series:
        return self.weights.abs().sum(axis=1)


def simulate(
    closes: pd.DataFrame,
    targets: pd.DataFrame,
    fee_bps: float = 10.0,
    slippage_bps: float = 5.0,
    band: float = 0.0,
) -> SimulationResult:
    """Run target weights through the book and return its daily net returns."""
    if not closes.index.equals(targets.index) or list(closes.columns) != list(targets.columns):
        raise ValueError("targets must share the closes' dates and columns")
    if band < 0:
        raise ValueError("band must not be negative")

    cost_rate = (fee_bps + slippage_bps) / 10_000
    asset_returns = closes.pct_change(fill_method=None).fillna(0.0).to_numpy()
    target = targets.fillna(0.0).to_numpy()
    days, assets = target.shape

    held = np.zeros(assets)
    out_returns = np.zeros(days)
    out_weights = np.zeros((days, assets))
    out_turnover = np.zeros(days)
    out_costs = np.zeros(days)
    trades = 0

    for t in range(days):
        growth = held * asset_returns[t]
        day_return = growth.sum()
        # Weights drift: each position grows with its asset, the book with the total.
        held = (held + growth) / (1 + day_return) if day_return > -1 else np.zeros(assets)

        gap = target[t] - held
        moving = np.abs(gap) > band
        # A target of zero always closes the position: a band must not leave a
        # sliver of an exited trade riding.
        moving |= (target[t] == 0) & (held != 0)
        traded = np.abs(gap[moving]).sum()
        before = held != 0
        held = np.where(moving, target[t], held)
        trades += int((before != (held != 0)).sum())

        cost = traded * cost_rate
        out_returns[t] = (1 + day_return) * (1 - cost) - 1
        out_weights[t] = held
        out_turnover[t] = traded
        out_costs[t] = cost

    index = closes.index
    return SimulationResult(
        returns=pd.Series(out_returns, index=index, name="returns"),
        weights=pd.DataFrame(out_weights, index=index, columns=closes.columns),
        turnover=pd.Series(out_turnover, index=index, name="turnover"),
        costs=pd.Series(out_costs, index=index, name="costs"),
        trades=trades,
    )
