"""The strategy backtester: timing, costs, metrics and the out-of-sample checks.

Every price here is synthetic, so the suite needs no network.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from tradingagents.quant import (
    TrendParams,
    apply_rating_overlay,
    compute_metrics,
    periods_per_year,
    run_report,
    simulate,
    trend_weights,
    walk_forward,
)


def _closes(values, start="2020-01-01", name="BTC-USD", freq="D"):
    index = pd.date_range(start, periods=len(values), freq=freq)
    return pd.DataFrame({name: np.asarray(values, dtype=float)}, index=index)


def _random_walk(days=1500, seed=0, drift=0.0005, vol=0.03, names=("BTC-USD",)):
    rng = np.random.default_rng(seed)
    index = pd.date_range("2018-01-01", periods=days, freq="D")
    data = {n: 100 * np.exp(np.cumsum(rng.normal(drift, vol, days))) for n in names}
    return pd.DataFrame(data, index=index)


@pytest.mark.unit
def test_a_target_first_earns_on_the_next_day():
    closes = _closes([100, 100, 110, 121])
    targets = pd.DataFrame({"BTC-USD": [0.0, 1.0, 1.0, 1.0]}, index=closes.index)
    result = simulate(closes, targets, fee_bps=0, slippage_bps=0)
    # Bought at day 1's close, so day 1 earns nothing and days 2 and 3 earn 10% each.
    assert result.returns.round(10).tolist() == [0.0, 0.0, 0.1, 0.1]


@pytest.mark.unit
def test_changing_a_future_price_leaves_the_past_alone():
    closes = _random_walk(400)
    params = TrendParams(lookback=50, vol_window=20)
    base = simulate(closes, trend_weights(closes, params, 365))
    shocked = closes.copy()
    shocked.iloc[300:] *= 3
    after = simulate(shocked, trend_weights(shocked, params, 365))
    pd.testing.assert_series_equal(base.returns.iloc[:300], after.returns.iloc[:300])


@pytest.mark.unit
def test_costs_are_charged_on_traded_weight():
    closes = _closes([100, 100, 100, 100])
    targets = pd.DataFrame({"BTC-USD": [0.0, 1.0, 1.0, 0.0]}, index=closes.index)
    result = simulate(closes, targets, fee_bps=10, slippage_bps=5)
    assert result.costs.round(10).tolist() == [0.0, 0.0015, 0.0, 0.0015]
    assert result.equity.iloc[-1] == pytest.approx((1 - 0.0015) ** 2)
    assert result.trades == 2


@pytest.mark.unit
def test_weights_drift_and_the_band_skips_small_rebalances():
    closes = _closes([100, 100, 120, 120])
    targets = pd.DataFrame({"BTC-USD": [0.5, 0.5, 0.5, 0.5]}, index=closes.index)
    lazy = simulate(closes, targets, fee_bps=10, slippage_bps=0, band=0.1)
    # +20% on half the book drifts the weight to 0.6/1.1 ~ 0.545, inside the band.
    assert lazy.weights.iloc[2, 0] == pytest.approx(0.6 / 1.1)
    assert lazy.turnover.iloc[2] == 0
    eager = simulate(closes, targets, fee_bps=10, slippage_bps=0, band=0.0)
    assert eager.weights.iloc[2, 0] == pytest.approx(0.5)
    assert eager.turnover.iloc[2] == pytest.approx(0.6 / 1.1 - 0.5)


@pytest.mark.unit
def test_an_exit_closes_the_whole_position_even_inside_the_band():
    closes = _closes([100, 100, 100])
    targets = pd.DataFrame({"BTC-USD": [0.03, 0.03, 0.0]}, index=closes.index)
    result = simulate(closes, targets, band=0.05)
    assert result.weights.iloc[-1, 0] == 0


@pytest.mark.unit
def test_trend_weights_hold_cash_below_the_average_and_through_the_warm_up():
    closes = _closes(list(range(100, 160)) + list(range(160, 100, -1)))
    weights = trend_weights(closes, TrendParams(lookback=10, vol_window=5), 365)
    assert (weights.iloc[:9] == 0).all().all()  # the 10-day average exists from day 10
    assert (weights.iloc[20:55] > 0).all().all()
    assert (weights.iloc[-10:] == 0).all().all()


@pytest.mark.unit
def test_trend_weights_respect_the_gross_cap():
    closes = _closes(np.linspace(100, 101, 200))  # nearly no volatility: raw weight is huge
    weights = trend_weights(closes, TrendParams(lookback=10, vol_window=5, max_gross=1.0), 365)
    assert weights.sum(axis=1).max() == pytest.approx(1.0)


@pytest.mark.unit
def test_metrics_on_a_known_path():
    index = pd.date_range("2021-01-01", periods=4, freq="D")
    returns = pd.Series([0.10, -0.50, 0.20, 0.0], index=index)
    m = compute_metrics(returns, ppy=365)
    assert m.total_return == pytest.approx(1.1 * 0.5 * 1.2 - 1)
    assert m.max_drawdown == pytest.approx(-0.5)
    assert m.worst_day == pytest.approx(-0.5)
    assert m.sharpe == pytest.approx(returns.mean() / returns.std() * math.sqrt(365))


@pytest.mark.unit
def test_periods_per_year_follows_the_calendar():
    assert periods_per_year(pd.date_range("2024-01-01", periods=10, freq="D")) == 365
    assert periods_per_year(pd.bdate_range("2024-01-01", periods=10)) == 252


@pytest.mark.unit
def test_overlay_scales_by_the_latest_live_rating():
    index = pd.date_range("2024-01-01", periods=10, freq="D")
    weights = pd.DataFrame({"BTC-USD": 0.4, "ETH-USD": 0.4}, index=index)
    ratings = {"BTC-USD": pd.Series({pd.Timestamp("2024-01-03"): "Sell",
                                     pd.Timestamp("2024-01-05"): "Underweight"})}
    out = apply_rating_overlay(weights, ratings, max_age_days=2)
    assert out["BTC-USD"].tolist() == [0.4, 0.4, 0.0, 0.0, 0.2, 0.2, 0.2, 0.4, 0.4, 0.4]
    assert (out["ETH-USD"] == 0.4).all()


@pytest.mark.unit
def test_overlay_rejects_a_rating_it_has_no_multiplier_for():
    index = pd.date_range("2024-01-01", periods=3, freq="D")
    weights = pd.DataFrame({"BTC-USD": 0.4}, index=index)
    with pytest.raises(ValueError, match="moon"):
        apply_rating_overlay(weights, {"BTC-USD": pd.Series({index[0]: "Moon"})})


@pytest.mark.unit
def test_walk_forward_tests_only_after_each_training_window():
    closes = _random_walk(1800, names=("BTC-USD", "ETH-USD"))
    params = TrendParams(lookback=50, vol_window=20)

    def run(w):
        return simulate(closes, w)

    result, folds = walk_forward(closes, params, [20, 50, 100], run, 365, train_years=2, test_months=6)
    assert folds and result is not None
    for fold in folds:
        assert fold.train_end < fold.test_start
        assert fold.lookback in (20, 50, 100)
    for a, b in zip(folds, folds[1:], strict=False):
        assert pd.Timestamp(b.test_start) == pd.Timestamp(a.test_end) + pd.Timedelta(days=1)
    # Nothing is held before the first test window.
    assert (result.weights.loc[: folds[0].train_end] == 0).all().all()


@pytest.mark.unit
def test_report_splits_in_and_out_of_sample():
    closes = _random_walk(1500, names=("BTC-USD", "ETH-USD"))
    report = run_report(closes, TrendParams(lookback=50, vol_window=20), split="2021-01-01",
                        lookbacks=[20, 50, 100], train_years=2)
    assert {"Strategy · in-sample", "Strategy · out-of-sample", "Buy & hold · in-sample",
            "Buy & hold · out-of-sample", "Walk-forward"} <= set(report.metrics)
    assert report.metrics["Strategy · in-sample"].end == "2020-12-31"
    assert report.metrics["Strategy · out-of-sample"].start == "2021-01-01"
    assert list(report.robustness.index) == [20, 50, 100]


@pytest.mark.unit
def test_report_rejects_a_split_inside_the_warm_up():
    closes = _random_walk(400)
    with pytest.raises(ValueError, match="warm-up"):
        run_report(closes, TrendParams(lookback=100), split="2018-02-01")


@pytest.mark.unit
def test_costs_lower_the_strategy_return():
    closes = _random_walk(800)
    params = TrendParams(lookback=20, vol_window=10)
    free = run_report(closes, params, fee_bps=0, slippage_bps=0, lookbacks=[20], train_years=1)
    paid = run_report(closes, params, fee_bps=50, slippage_bps=50, lookbacks=[20], train_years=1)
    assert paid.metrics["Strategy"].total_return < free.metrics["Strategy"].total_return
