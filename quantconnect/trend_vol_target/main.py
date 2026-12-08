# region imports
from AlgorithmImports import *
# endregion

"""Volatility-targeted crypto trend-following, for QuantConnect LEAN.

The same rules as `tradingagents quant-backtest`:
- hold a coin while its daily close is above its `lookback`-day moving average;
- size it to an equal share of an annual volatility target (vol_target / n),
  using the last `vol_window` daily returns;
- scale the book down (never up) to `max_gross`; no leverage, no shorts;
- skip rebalances smaller than `band`; an exit always closes the position.

A target is set from a settled daily bar and filled afterwards, so nothing
trades on a price before it exists. Fees come from the Coinbase brokerage model.

Optional agent filter: upload a CSV named `ratings.csv` to the Object Store
with rows `date,ticker,rating` (export one with
`python quantconnect/export_ratings.py`). A Sell closes the position, an
Underweight halves it; Buy, Overweight and Hold keep it. A rating stays in
force for `rating_max_age` days.
"""

import math
from datetime import date, timedelta

RATING_MULTIPLIERS = {"buy": 1.0, "overweight": 1.0, "hold": 1.0, "underweight": 0.5, "sell": 0.0}


def target_weight(closes, lookback, vol_window, budget, periods_per_year=365):
    """Weight for one asset from its closes, oldest first; 0 until both windows fill."""
    if len(closes) < max(lookback, vol_window + 1):
        return 0.0
    sma = sum(closes[-lookback:]) / lookback
    if closes[-1] <= sma:
        return 0.0
    window = closes[-(vol_window + 1):]
    returns = [window[i] / window[i - 1] - 1 for i in range(1, len(window))]
    mean = sum(returns) / len(returns)
    var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    vol = math.sqrt(var) * math.sqrt(periods_per_year)
    return budget / vol if vol > 0 else 0.0


def parse_ratings(text):
    """{ticker: [(date, multiplier), ...]} from `date,ticker,rating` CSV text."""
    out = {}
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 3 or parts[0].lower() == "date":
            continue
        date_text, ticker, rating = parts
        if rating.lower() not in RATING_MULTIPLIERS:
            continue
        year, month, day = (int(x) for x in date_text.split("-"))
        key = ticker.upper().replace("-", "").replace("/", "")
        out.setdefault(key, []).append((date(year, month, day), RATING_MULTIPLIERS[rating.lower()]))
    for rows in out.values():
        rows.sort()
    return out


def rating_multiplier(rows, as_of, max_age_days):
    """Multiplier of the latest rating made on or before `as_of`, or 1.0 when none is live."""
    live = 1.0
    for rated, multiplier in rows:
        if rated > as_of:
            break
        live = multiplier if (as_of - rated).days <= max_age_days else 1.0
    return live


class TrendVolTarget(QCAlgorithm):

    def initialize(self):
        self.set_start_date(*self._date_param("start", "2018-01-01"))
        self.set_end_date(*self._date_param("end", "2026-12-01"))
        self.set_account_currency("USD")
        self.set_cash(int(self.get_parameter("cash", 100000)))
        self.set_brokerage_model(BrokerageName.COINBASE, AccountType.CASH)
        # Keep some cash aside so fees never make an order exceed the balance.
        self.settings.free_portfolio_value_percentage = 0.02

        self.lookback = int(self.get_parameter("lookback", 100))
        self.vol_target = float(self.get_parameter("vol_target", 0.20))
        self.vol_window = int(self.get_parameter("vol_window", 30))
        self.max_gross = float(self.get_parameter("max_gross", 1.0))
        self.band = float(self.get_parameter("band", 0.05))
        self.rating_max_age = int(self.get_parameter("rating_max_age", 30))
        tickers = (self.get_parameter("tickers") or "BTCUSD,ETHUSD").split(",")

        self.symbols = [self.add_crypto(t.strip(), Resolution.DAILY, Market.COINBASE).symbol for t in tickers]
        self.history_len = max(self.lookback, self.vol_window + 1)
        self.closes = {s: RollingWindow[float](self.history_len) for s in self.symbols}
        self.set_benchmark(self.symbols[0])

        # Seed the windows so trading starts on day one instead of after the warm-up.
        history = self.history(self.symbols, self.history_len, Resolution.DAILY)
        if not history.empty:
            for symbol in self.symbols:
                if symbol in history.index.get_level_values(0):
                    for close in history.loc[symbol]["close"]:
                        self.closes[symbol].add(float(close))

        self.ratings = {}
        if self.object_store.contains_key("ratings.csv"):
            self.ratings = parse_ratings(self.object_store.read("ratings.csv"))
            self.log(f"Loaded agent ratings for {sorted(self.ratings)}")

    def _date_param(self, name, default):
        year, month, day = (int(x) for x in (self.get_parameter(name) or default).split("-"))
        return year, month, day

    def on_data(self, data: Slice):
        updated = False
        for symbol in self.symbols:
            bar = data.bars.get(symbol)
            if bar is not None:
                self.closes[symbol].add(float(bar.close))
                updated = True
        if not updated or self.is_warming_up:
            return

        budget = self.vol_target / len(self.symbols)
        targets = {}
        for symbol in self.symbols:
            closes = list(self.closes[symbol])[::-1]  # RollingWindow is newest first
            weight = target_weight(closes, self.lookback, self.vol_window, budget)
            rows = self.ratings.get(symbol.value.upper())
            if rows:
                # A daily bar ending at midnight is the previous day's session.
                as_of = (self.time - timedelta(days=1)).date()
                weight *= rating_multiplier(rows, as_of, self.rating_max_age)
            targets[symbol] = weight

        gross = sum(targets.values())
        if gross > self.max_gross:
            targets = {s: w * self.max_gross / gross for s, w in targets.items()}

        equity = self.portfolio.total_portfolio_value
        # Sells first, so their cash is there for the buys.
        for symbol, target in sorted(targets.items(), key=lambda kv: kv[1] - self._weight(kv[0], equity)):
            current = self._weight(symbol, equity)
            if target == 0 and self.portfolio[symbol].invested:
                self.liquidate(symbol)
            elif target > 0 and abs(target - current) > self.band:
                self.set_holdings(symbol, target)

        self.plot("Exposure", "Gross", sum(self._weight(s, equity) for s in self.symbols))

    def _weight(self, symbol, equity):
        return self.portfolio[symbol].holdings_value / equity if equity > 0 else 0.0
