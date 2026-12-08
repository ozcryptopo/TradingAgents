"""The checks that separate an edge from a fitted curve.

- In-sample against out-of-sample: the rules are judged on data they were
  never tuned on, split at a date chosen before looking.
- Robustness: neighbouring lookbacks should do about as well as the chosen one.
- Walk-forward: the lookback is re-picked on a rolling training window and
  traded only on the period after it, so every reported day is out of sample.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

import pandas as pd

from tradingagents.quant.engine import SimulationResult, simulate
from tradingagents.quant.metrics import Metrics, compute_metrics, periods_per_year, yearly_returns
from tradingagents.quant.strategy import TrendParams, buy_and_hold_weights, trend_weights


@dataclass
class WalkForwardFold:
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    lookback: int
    train_sharpe: float


@dataclass
class StrategyReport:
    params: TrendParams
    ppy: int
    split: str | None
    metrics: dict[str, Metrics] = field(default_factory=dict)
    robustness: pd.DataFrame | None = None
    folds: list[WalkForwardFold] = field(default_factory=list)
    yearly: pd.DataFrame | None = None
    curves: pd.DataFrame | None = None


def _measure(result: SimulationResult, ppy: int, start=None, end=None) -> Metrics:
    window = result.returns.loc[start:end]
    trades = int(((result.weights.loc[window.index] != 0).astype(int).diff().abs()).sum().sum())
    return compute_metrics(window, ppy, result.exposure, result.turnover, trades)


def robustness(
    closes: pd.DataFrame,
    params: TrendParams,
    lookbacks: list[int],
    run: Callable[[pd.DataFrame], SimulationResult],
    ppy: int,
    end: str | None = None,
) -> pd.DataFrame:
    """Sharpe, CAGR and drawdown for each lookback, through ``end`` only."""
    rows = []
    for lookback in lookbacks:
        result = run(trend_weights(closes, replace(params, lookback=lookback), ppy))
        m = _measure(result, ppy, end=end)
        rows.append({"lookback": lookback, "sharpe": m.sharpe, "cagr": m.cagr,
                     "max_drawdown": m.max_drawdown, "trades": m.trades})
    return pd.DataFrame(rows).set_index("lookback")


def walk_forward(
    closes: pd.DataFrame,
    params: TrendParams,
    lookbacks: list[int],
    run: Callable[[pd.DataFrame], SimulationResult],
    ppy: int,
    train_years: int = 3,
    test_months: int = 6,
) -> tuple[SimulationResult | None, list[WalkForwardFold]]:
    """Re-pick the lookback every ``test_months`` from the prior ``train_years``.

    Every candidate's weights are computed causally over the whole history, so
    the weights in a test window are exactly what that lookback would have
    held live. The chosen candidates' weights are stitched together and
    simulated once, so switching lookbacks between folds pays its trading costs.
    """
    candidates = {lb: trend_weights(closes, replace(params, lookback=lb), ppy) for lb in lookbacks}
    results = {lb: run(w) for lb, w in candidates.items()}

    # Training starts once the slowest candidate can hold a position, so a long
    # lookback is not scored on months it was forced to sit in cash.
    last = closes.index[-1]
    origin = closes.index[min(max(*lookbacks, params.vol_window), len(closes) - 1)]
    folds, stitched = [], pd.DataFrame(0.0, index=closes.index, columns=closes.columns)
    test_start = origin + pd.DateOffset(years=train_years)
    while test_start <= last:
        test_end = min(test_start + pd.DateOffset(months=test_months) - pd.Timedelta(days=1), last)
        train_from = max(origin, test_start - pd.DateOffset(years=train_years))
        train_to = test_start - pd.Timedelta(days=1)
        scores = {lb: _measure(r, ppy, train_from, train_to).sharpe for lb, r in results.items()}
        best = max(scores, key=lambda lb: (scores[lb], -lb))
        stitched.loc[test_start:test_end] = candidates[best].loc[test_start:test_end].to_numpy()
        folds.append(WalkForwardFold(
            train_from.strftime("%Y-%m-%d"), train_to.strftime("%Y-%m-%d"),
            test_start.strftime("%Y-%m-%d"), test_end.strftime("%Y-%m-%d"), best, scores[best],
        ))
        test_start = test_end + pd.Timedelta(days=1)

    if not folds:
        return None, []
    return run(stitched), folds


def run_report(
    closes: pd.DataFrame,
    params: TrendParams,
    split: str | None = None,
    fee_bps: float = 10.0,
    slippage_bps: float = 5.0,
    band: float = 0.05,
    lookbacks: list[int] | None = None,
    train_years: int = 3,
    test_months: int = 6,
    overlay: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
) -> StrategyReport:
    """Strategy against buy-and-hold, split in and out of sample, plus walk-forward."""
    closes = closes.sort_index().ffill()
    ppy = periods_per_year(closes.index)

    def run(weights: pd.DataFrame) -> SimulationResult:
        return simulate(closes, weights, fee_bps=fee_bps, slippage_bps=slippage_bps, band=band)

    strategy = run(trend_weights(closes, params, ppy))
    benchmark = run(buy_and_hold_weights(closes))
    runs = {"Strategy": strategy, "Buy & hold": benchmark}
    if overlay is not None:
        runs["Strategy + agents"] = run(overlay(trend_weights(closes, params, ppy)))

    report = StrategyReport(params=params, ppy=ppy, split=split)
    # Skip the warm-up, when the strategy cannot hold anything yet, so it is
    # not credited with sitting out a crash it could not have seen.
    warm = closes.index[min(max(params.lookback, params.vol_window), len(closes) - 1)]
    split_ts = pd.Timestamp(split) if split else None
    if split_ts is not None and not (warm < split_ts <= closes.index[-1]):
        raise ValueError(f"the split {split} must fall after the warm-up ({warm.date()}) and within the data")

    for name, result in runs.items():
        if split_ts is None:
            report.metrics[f"{name}"] = _measure(result, ppy, warm)
        else:
            report.metrics[f"{name} · in-sample"] = _measure(result, ppy, warm, split_ts - pd.Timedelta(days=1))
            report.metrics[f"{name} · out-of-sample"] = _measure(result, ppy, split_ts)

    lookbacks = sorted(set(lookbacks or [20, 50, 100, 150, 200]) | {params.lookback})
    report.robustness = robustness(
        closes, params, lookbacks, run, ppy,
        end=(split_ts - pd.Timedelta(days=1)) if split_ts is not None else None,
    )

    wf, report.folds = walk_forward(closes, params, lookbacks, run, ppy, train_years, test_months)
    if wf is not None:
        report.metrics["Walk-forward"] = _measure(wf, ppy, report.folds[0].test_start)
        runs["Walk-forward"] = wf

    starts = dict.fromkeys(runs, warm)
    if report.folds:
        starts["Walk-forward"] = pd.Timestamp(report.folds[0].test_start)
    report.yearly = pd.DataFrame(
        {name: yearly_returns(r.returns.loc[starts[name]:]) for name, r in runs.items()}
    )
    report.curves = pd.DataFrame({name: r.equity for name, r in runs.items()})
    return report
