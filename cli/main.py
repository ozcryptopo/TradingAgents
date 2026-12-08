import sys
from enum import StrEnum
from typing import Annotated

import typer
from rich.markup import escape

from cli.display import console
from cli.models import AnalystType, AssetType
from cli.prompts import filter_analysts_for_asset_type, parse_analysts
from cli.run import run_analysis
from tradingagents.backtest import iter_grid, run_backtest, summarize
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.llm_clients.openai_client import SIGNED_IN_PROVIDERS
from tradingagents.portfolio import load_portfolio

# prompt_toolkit's win32 output module is importable only on Windows (it asserts
# the platform at import time), so gate on the platform rather than catching the
# failure — that way a genuinely broken prompt_toolkit on Windows still surfaces
# instead of silently disabling the handler below. Off Windows this stays an
# empty tuple, which `except` accepts and never matches (#1138).
if sys.platform == "win32":  # pragma: no cover - platform dependent
    from prompt_toolkit.output.win32 import NoConsoleScreenBufferError

    _NO_CONSOLE_ERRORS: tuple[type[BaseException], ...] = (NoConsoleScreenBufferError,)
else:
    _NO_CONSOLE_ERRORS = ()

app = typer.Typer(
    name="TradingAgents",
    help="TradingAgents CLI: Multi-Agents LLM Financial Trading Framework",
    add_completion=True,  # Enable shell completion
)


@app.callback(invoke_without_command=True)
def analyze(
    ctx: typer.Context,
    checkpoint: bool | None = typer.Option(
        None,
        "--checkpoint/--no-checkpoint",
        help="Enable/disable checkpoint-resume (save state after each node so a "
        "crashed run can resume). Omit to honor TRADINGAGENTS_CHECKPOINT_ENABLED.",
    ),
    clear_checkpoints: bool = typer.Option(
        False,
        "--clear-checkpoints",
        help="Delete all saved checkpoints before running (force fresh start).",
    ),
    portfolio: str = typer.Option(
        None,
        "--portfolio",
        help="JSON file with current holdings and cash, so the trader, risk and "
        "portfolio agents size against your actual position.",
    ),
    ticker: str = typer.Option(None, "--ticker", help="Ticker to analyze, e.g. NVDA or 0700.HK; skips the prompt"),
    date: str = typer.Option(None, "--date", help="Analysis date, YYYY-MM-DD; skips the prompt"),
    analysts: str = typer.Option(
        None, "--analysts", help="Comma-separated analysts, e.g. market,news; skips the prompt"
    ),
    save: bool | None = typer.Option(
        None, "--save/--no-save", help="Save the report under results_dir without asking"
    ),
    show: bool | None = typer.Option(
        None, "--show/--no-show", help="Show the full report at the end without asking"
    ),
    html: bool | None = typer.Option(
        None, "--html/--no-html",
        help="Save the report as one HTML page too, complete_report.html, without asking (default: yes)",
    ),
):
    """Run an analysis. This is what a bare `tradingagents` does.

    Flags answer their questions; with provider, models, depth and language also
    set through TRADINGAGENTS_* variables, the run asks nothing.
    """
    if ctx.invoked_subcommand is not None:
        return
    if clear_checkpoints:
        from tradingagents.graph.checkpointer import clear_all_checkpoints
        n = clear_all_checkpoints(DEFAULT_CONFIG["data_cache_dir"])
        console.print(f"[yellow]Cleared {n} checkpoint(s).[/yellow]")
    portfolio_context = None
    if portfolio:
        try:
            portfolio_context = load_portfolio(portfolio)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from None

    try:
        flags = {"ticker": ticker, "date": date, "analysts": analysts, "save": save, "show": show, "html": html}
        run_analysis(checkpoint=checkpoint, portfolio=portfolio_context, flags=flags)
    except _NO_CONSOLE_ERRORS:
        # A terminal with no console buffer cannot host the interactive prompts.
        # Emit one actionable line on stderr instead of a prompt_toolkit
        # traceback; plain text, since rich may not render here either (#1138).
        typer.echo(
            "Error: no Windows console available. The interactive CLI needs a real "
            "console buffer — run it from Windows Terminal, PowerShell, or cmd.exe "
            "rather than a piped or embedded terminal.",
            err=True,
        )
        raise typer.Exit(code=1) from None


@app.command()
def backtest(
    tickers: str = typer.Argument(..., help="Comma-separated tickers, e.g. NVDA,AAPL"),
    start: str = typer.Option(..., "--start", help="First analysis date, YYYY-MM-DD"),
    end: str = typer.Option(..., "--end", help="Last analysis date, YYYY-MM-DD"),
    every: int = typer.Option(7, "--every", help="Days between analysis dates"),
    analysts: str = typer.Option(
        None, "--analysts", help="Comma-separated analysts to run: market, sentiment, news, fundamentals; omit for all the asset type allows"
    ),
    asset_type: str = typer.Option("stock", "--asset-type", help="stock or crypto"),
    portfolio: str = typer.Option(
        None, "--portfolio", help="JSON file with holdings and cash, held constant across the grid"
    ),
    run_id: str = typer.Option(
        None, "--run-id", help="Continue an earlier sweep: its cells are skipped and its log reused"
    ),
):
    """Score past decisions over a grid of tickers and dates."""

    try:
        dates = iter_grid(start, end, every)
        book = load_portfolio(portfolio) if portfolio else None
        kind = AssetType(asset_type.strip().lower())
        # The analysts are named and checked as for an analysis; without a
        # choice, every analyst the asset type allows runs.
        chosen = (parse_analysts(analysts, kind) if analysts
                  else filter_analysts_for_asset_type(list(AnalystType), kind))
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    names = [t.strip() for t in tickers.split(",") if t.strip()]
    if not names:
        console.print("[red]No ticker to analyze; pass them comma-separated, e.g. NVDA,AAPL[/red]")
        raise typer.Exit(code=1)

    def show_progress(done, total, ticker, date):
        console.print(f"[dim][{done}/{total}] {ticker} {date}[/dim]")

    kwargs = {"asset_type": kind.value, "portfolio": book, "run_id": run_id, "progress": show_progress,
              "selected_analysts": [a.value for a in chosen]}

    try:
        result = run_backtest(names, dates, DEFAULT_CONFIG, **kwargs)
    except Exception as exc:  # a missing key or an unknown analyst is a setup error
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None
    console.print(summarize(result).render())
    console.print(f"\nRan {result.cells_run} cells, skipped {result.skipped}. Log: {result.log_path}")
    console.print(f"Continue or settle this sweep: --run-id {result.run_id}")
    for ticker, date, reason in result.failures:
        console.print(f"[yellow]failed:[/yellow] {ticker} {date}: {reason}")
    for ticker, reason in result.settlement_failures:
        console.print(f"[yellow]unsettled:[/yellow] {ticker}: {reason}")


@app.command("quant-backtest")
def quant_backtest(
    tickers: str = typer.Argument(..., help="Comma-separated tickers, e.g. BTC-USD,ETH-USD"),
    start: str = typer.Option("2018-01-01", "--start", help="First day of price history, YYYY-MM-DD"),
    end: str = typer.Option(None, "--end", help="Last day, YYYY-MM-DD; omit for the latest settled close"),
    split: str = typer.Option(
        None, "--split", help="Out-of-sample from this date, YYYY-MM-DD; pick it before looking at results"
    ),
    lookback: int = typer.Option(100, "--lookback", help="Moving-average days; long while the close is above it"),
    vol_target: float = typer.Option(0.20, "--vol-target", help="Annualized volatility the book aims for"),
    vol_window: int = typer.Option(30, "--vol-window", help="Days of returns behind the volatility estimate"),
    max_gross: float = typer.Option(1.0, "--max-gross", help="Cap on total weight; 1 means no leverage"),
    fee_bps: float = typer.Option(10.0, "--fee-bps", help="Exchange fee per unit traded, in basis points"),
    slippage_bps: float = typer.Option(5.0, "--slippage-bps", help="Slippage per unit traded, in basis points"),
    band: float = typer.Option(0.05, "--band", help="Skip rebalances smaller than this weight"),
    lookbacks: str = typer.Option(
        "20,50,100,150,200", "--lookbacks", help="Lookbacks for the robustness table and walk-forward"
    ),
    train_years: int = typer.Option(3, "--train-years", help="Walk-forward training window, years"),
    test_months: int = typer.Option(6, "--test-months", help="Walk-forward test window, months"),
    with_agents: bool = typer.Option(
        False, "--with-agents", help="Add a run filtered by the agents' ratings in the memory log"
    ),
    ratings_log: str = typer.Option(
        None, "--ratings-log", help="Memory log to read ratings from, e.g. the Log a `backtest` sweep printed; "
        "default is your own memory log"
    ),
    rating_max_age: int = typer.Option(30, "--rating-max-age", help="Days a rating stays in force"),
    out: str = typer.Option(None, "--out", help="Directory for equity-curve and metrics CSVs"),
):
    """Backtest a volatility-targeted trend strategy with costs, out-of-sample and walk-forward checks."""
    from pathlib import Path

    import pandas as pd

    from cli.quant import render_report
    from tradingagents.dataflows.errors import VendorError
    from tradingagents.dataflows.vendors.yahoo.ohlcv import load_daily_closes
    from tradingagents.quant import (
        TrendParams,
        apply_rating_overlay,
        ratings_from_memory_log,
        run_report,
    )

    names = [t.strip().upper() for t in tickers.split(",") if t.strip()]
    if not names:
        console.print("[red]No ticker to test; pass them comma-separated, e.g. BTC-USD,ETH-USD[/red]")
        raise typer.Exit(code=1)
    try:
        params = TrendParams(lookback=lookback, vol_target=vol_target, vol_window=vol_window, max_gross=max_gross)
        grid = [int(x) for x in lookbacks.split(",") if x.strip()]
        closes = pd.concat([load_daily_closes(n, start, end).rename(n) for n in names], axis=1)
    except (ValueError, VendorError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    overlay = None
    if with_agents or ratings_log:
        log_config = {"memory_log_path": ratings_log or DEFAULT_CONFIG["memory_log_path"]}
        ratings = {n: ratings_from_memory_log(log_config, n) for n in names}
        found = sum(len(r) for r in ratings.values())
        console.print(f"[dim]{found} agent rating(s) found in {log_config['memory_log_path']}[/dim]")
        if found == 0:
            console.print("[yellow]No ratings to apply; run `tradingagents backtest` over these tickers first.[/yellow]")
        else:
            def overlay(weights):
                return apply_rating_overlay(weights, ratings, max_age_days=rating_max_age)

    try:
        report = run_report(
            closes, params, split=split, fee_bps=fee_bps, slippage_bps=slippage_bps, band=band,
            lookbacks=grid, train_years=train_years, test_months=test_months, overlay=overlay,
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    for table in render_report(report):
        console.print(table)
    console.print(
        f"[dim]Costs: {fee_bps + slippage_bps:g} bps per unit traded; band {band:g}. "
        "Past results do not guarantee future returns.[/dim]"
    )

    if out:
        folder = Path(out).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        report.curves.to_csv(folder / "equity_curves.csv", index_label="date")
        pd.DataFrame({k: m.as_dict() for k, m in report.metrics.items()}).T.to_csv(folder / "metrics.csv")
        console.print(f"Wrote equity_curves.csv and metrics.csv to {folder}")


# The plans `login` and `logout` take: the providers signed in to, not keyed.
Plan = StrEnum("Plan", {name: name for name in SIGNED_IN_PROVIDERS})


@app.command()
def login(plan: Annotated[Plan, typer.Argument(help="The plan to sign in with")]):
    """Sign in with your ChatGPT Plus or Pro plan, for the chatgpt provider."""
    from tradingagents.llm_clients import chatgpt_auth

    try:
        # One unwrapped line, so the sign-in address can be copied whole.
        email = chatgpt_auth.sign_in(
            say=lambda line: console.print(line, soft_wrap=True, markup=False, highlight=False))
    except chatgpt_auth.ChatGPTAuthError as exc:
        console.print(f"[red]{escape(str(exc))}[/red]")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Signed in to ChatGPT as {escape(email)}.[/green]")


@app.command()
def logout(plan: Annotated[Plan, typer.Argument(help="The plan to sign out of")]):
    """Sign out of your ChatGPT plan: revoke this machine's access and forget it."""
    from tradingagents.llm_clients import chatgpt_auth

    outcome = chatgpt_auth.sign_out()
    if outcome == "revoked":
        console.print("Signed out of ChatGPT.")
    elif outcome == "forgotten":
        console.print("[yellow]Signed out here, but OpenAI could not be reached to revoke the sign-in; "
                      "it stays valid at OpenAI until it expires.[/yellow]")
    else:
        console.print("Not signed in to ChatGPT.")


if __name__ == "__main__":
    app()
