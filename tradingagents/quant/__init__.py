"""Rules-based strategy backtesting: a portfolio simulator with costs.

``tradingagents.backtest`` scores the agents' decisions one cell at a time and
deliberately simulates no portfolio. This package is the other half: it runs a
mechanical strategy through a cash ledger with fees, slippage and position
drift, and reports the numbers that decide whether an edge is real (Sharpe,
drawdown, in-sample against out-of-sample, walk-forward). The agents' ratings
can be layered on top as a filter, to test whether they add anything.
"""

from tradingagents.quant.engine import SimulationResult, simulate
from tradingagents.quant.metrics import Metrics, compute_metrics, periods_per_year, yearly_returns
from tradingagents.quant.overlay import apply_rating_overlay, ratings_from_memory_log
from tradingagents.quant.research import (
    StrategyReport,
    WalkForwardFold,
    robustness,
    run_report,
    walk_forward,
)
from tradingagents.quant.strategy import TrendParams, buy_and_hold_weights, trend_weights
