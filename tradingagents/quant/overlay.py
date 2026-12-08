"""The agents' ratings as a filter on a strategy's weights.

A rating dated d was made from information through d's close, so it can set
the target at d's close and first earns on d+1, the same timing as every other
target. It stays in force until the next rating for the ticker, or until it is
``max_age_days`` old, after which the strategy trades unfiltered again.
"""

from __future__ import annotations

import pandas as pd

from tradingagents.memory import TradingMemoryLog

# How much of the strategy's position each rating keeps.
DEFAULT_MULTIPLIERS = {
    "buy": 1.0,
    "overweight": 1.0,
    "hold": 1.0,
    "underweight": 0.5,
    "sell": 0.0,
}


def ratings_from_memory_log(config: dict, ticker: str) -> pd.Series:
    """The ticker's ratings in the memory log, by date (a REVIEW is not a rating)."""
    rows = [
        (pd.Timestamp(e["date"]).normalize(), e["rating"])
        for e in TradingMemoryLog(config).load_entries()
        if e["ticker"].upper() == ticker.upper() and e["rating"].lower() in DEFAULT_MULTIPLIERS
    ]
    if not rows:
        return pd.Series(dtype=object, name=ticker)
    series = pd.Series(dict(rows), name=ticker).sort_index()
    return series[~series.index.duplicated(keep="last")]


def apply_rating_overlay(
    weights: pd.DataFrame,
    ratings: dict[str, pd.Series],
    max_age_days: int = 30,
    multipliers: dict[str, float] | None = None,
) -> pd.DataFrame:
    """Scale each asset's weights by its latest rating; assets without ratings are untouched."""
    table = {k.lower(): v for k, v in (multipliers or DEFAULT_MULTIPLIERS).items()}
    out = weights.copy()
    for ticker, series in ratings.items():
        if ticker not in out.columns or series.empty:
            continue
        factor = series.str.lower().map(table)
        if factor.isna().any():
            unknown = sorted(set(series[factor.isna()].str.lower()))
            raise ValueError(f"no multiplier for rating(s) {unknown}")
        dated = pd.DataFrame({"factor": factor, "rated": factor.index})
        # Each day takes the latest rating made on or before it.
        aligned = dated.reindex(out.index.union(dated.index)).ffill().reindex(out.index)
        age = (out.index - pd.DatetimeIndex(aligned["rated"])).days
        live = aligned["rated"].notna().to_numpy() & (age <= max_age_days)
        out[ticker] = out[ticker] * aligned["factor"].where(live, 1.0).to_numpy()
    return out
