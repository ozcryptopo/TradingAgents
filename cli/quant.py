"""Tables for ``tradingagents quant-backtest``."""

from __future__ import annotations

from rich.table import Table

from tradingagents.quant import StrategyReport


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


def render_report(report: StrategyReport) -> list[Table]:
    p = report.params
    metrics = Table(
        title=(f"Trend {p.lookback}d · vol target {p.vol_target:.0%} · vol window {p.vol_window}d"
               f" · max gross {p.max_gross:g} · {report.ppy} days/yr"),
        title_justify="left",
    )
    metrics.add_column("Run")
    for heading in ("Period", "CAGR", "Vol", "Sharpe", "Sortino", "Max DD", "DD days",
                    "Calmar", "Exposure", "Turnover/yr", "Trades", "+Months"):
        metrics.add_column(heading, justify="right")
    for name, m in report.metrics.items():
        metrics.add_row(
            name, f"{m.start} → {m.end}", _pct(m.cagr), f"{m.volatility:.0%}", f"{m.sharpe:.2f}",
            f"{m.sortino:.2f}", _pct(m.max_drawdown), str(m.max_drawdown_days), f"{m.calmar:.2f}",
            f"{m.exposure:.0%}", f"{m.turnover:.1f}x", str(m.trades), f"{m.positive_months:.0%}",
        )

    tables = [metrics]

    if report.robustness is not None:
        span = f"before {report.split}" if report.split else "whole period"
        robust = Table(title=f"Robustness: lookbacks, in-sample ({span})", title_justify="left")
        for heading in ("Lookback", "Sharpe", "CAGR", "Max DD", "Trades"):
            robust.add_column(heading, justify="right")
        for lookback, row in report.robustness.iterrows():
            mark = " ◀" if lookback == p.lookback else ""
            robust.add_row(f"{lookback}d{mark}", f"{row.sharpe:.2f}", _pct(row.cagr),
                           _pct(row.max_drawdown), str(int(row.trades)))
        tables.append(robust)

    if report.folds:
        folds = Table(title="Walk-forward: lookback picked on each training window", title_justify="left")
        for heading in ("Train", "Test", "Lookback", "Train Sharpe"):
            folds.add_column(heading, justify="right")
        for f in report.folds:
            folds.add_row(f"{f.train_start} → {f.train_end}", f"{f.test_start} → {f.test_end}",
                          f"{f.lookback}d", f"{f.train_sharpe:.2f}")
        tables.append(folds)

    if report.yearly is not None and not report.yearly.empty:
        yearly = Table(title="Calendar-year returns", title_justify="left")
        yearly.add_column("Year", justify="right")
        for name in report.yearly.columns:
            yearly.add_column(name, justify="right")
        for year, row in report.yearly.iterrows():
            yearly.add_row(str(year), *("" if v != v else _pct(v) for v in row))
        tables.append(yearly)

    return tables
