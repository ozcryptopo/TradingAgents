"""Checks on what clients type into the dashboard."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from tradingagents.dataflows.symbols import crypto_base, normalize_symbol, safe_ticker_component

MAX_WATCHLIST = 10
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_ticker(raw: str) -> tuple[str, str]:
    """A typed symbol as (canonical ticker, 'stock' or 'crypto'); ValueError if unusable."""
    raw = (raw or "").strip()
    if not raw:
        raise ValueError("Enter a ticker symbol.")
    ticker = normalize_symbol(raw)
    try:
        safe_ticker_component(ticker, max_len=20)
    except ValueError as exc:
        raise ValueError(f"{raw!r} is not a valid ticker symbol.") from exc
    return ticker, ("crypto" if crypto_base(ticker) else "stock")


def clean_watchlist(raw: str) -> str:
    """Normalize a comma or space separated watchlist; ValueError on a bad entry."""
    items = [part for part in re.split(r"[,\s]+", raw or "") if part]
    tickers: list[str] = []
    for item in items:
        ticker, _ = clean_ticker(item)
        if ticker not in tickers:
            tickers.append(ticker)
    if len(tickers) > MAX_WATCHLIST:
        raise ValueError(f"A watchlist can hold at most {MAX_WATCHLIST} tickers.")
    return ",".join(tickers)


def clean_trade_date(raw: str) -> str:
    """An analysis date in YYYY-MM-DD form, not in the future."""
    try:
        value = date.fromisoformat((raw or "").strip())
    except ValueError as exc:
        raise ValueError("Enter the date as YYYY-MM-DD.") from exc
    if value > datetime.now(UTC).date():
        raise ValueError("The analysis date cannot be in the future.")
    if value.year < 2000:
        raise ValueError("Pick a date from 2000 onward.")
    return value.isoformat()


def clean_email(raw: str) -> str:
    email = (raw or "").strip().lower()
    if not _EMAIL.fullmatch(email) or len(email) > 254:
        raise ValueError("Enter a valid email address.")
    return email
