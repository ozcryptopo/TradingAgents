"""The QuantConnect algorithm sizes positions as `tradingagents.quant` does.

LEAN is not installed here, so the algorithm is loaded with a stub for
`AlgorithmImports` and only its pure functions are checked.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tradingagents.quant import TrendParams, trend_weights

ALGORITHM = Path(__file__).resolve().parents[1] / "quantconnect" / "trend_vol_target" / "main.py"


@pytest.fixture(scope="module")
def algo():
    stub = types.ModuleType("AlgorithmImports")
    stub.QCAlgorithm = object
    stub.Slice = object
    saved = sys.modules.get("AlgorithmImports")
    sys.modules["AlgorithmImports"] = stub
    try:
        spec = importlib.util.spec_from_file_location("qc_trend_vol_target", ALGORITHM)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    finally:
        if saved is None:
            sys.modules.pop("AlgorithmImports", None)
        else:
            sys.modules["AlgorithmImports"] = saved


@pytest.mark.unit
def test_target_weight_matches_the_local_strategy(algo):
    rng = np.random.default_rng(3)
    prices = 100 * np.exp(np.cumsum(rng.normal(0.001, 0.03, 400)))
    closes = pd.DataFrame({"BTC-USD": prices, "ETH-USD": prices[::-1]},
                          index=pd.date_range("2020-01-01", periods=400, freq="D"))
    params = TrendParams(lookback=50, vol_target=0.2, vol_window=20, max_gross=10.0)
    expected = trend_weights(closes, params, 365)
    for column in closes.columns:
        series = closes[column].tolist()
        for t in (10, 49, 50, 120, 250, 399):
            got = algo.target_weight(series[: t + 1], 50, 20, budget=0.1)
            assert got == pytest.approx(expected[column].iloc[t]), (column, t)


@pytest.mark.unit
def test_ratings_parse_and_expire(algo):
    rows = algo.parse_ratings("date,ticker,rating\n2024-01-03,BTCUSD,Sell\n2024-01-05,BTC-USD,Underweight\n"
                              "2024-01-04,BTCUSD,REVIEW\n")["BTCUSD"]
    assert rows == [(date(2024, 1, 3), 0.0), (date(2024, 1, 5), 0.5)]
    assert algo.rating_multiplier(rows, date(2024, 1, 2), 2) == 1.0
    assert algo.rating_multiplier(rows, date(2024, 1, 4), 2) == 0.0
    assert algo.rating_multiplier(rows, date(2024, 1, 7), 2) == 0.5
    assert algo.rating_multiplier(rows, date(2024, 1, 8), 2) == 1.0
