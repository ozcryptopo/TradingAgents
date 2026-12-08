# Build Bible: Volatility-Targeted Crypto Trend Strategy

**For:** the AI agent building this strategy on QuantConnect (LEAN, Python).
**Read all of it before writing code.** Every rule here is deliberate. If a rule seems wrong, say so and why in your report. Do not silently change it.

---

## 0. Mission

Build, backtest and validate a long-only, volatility-targeted trend-following strategy on BTC and ETH. The goal is **not** the highest backtest return. The goal is an honest answer to one question:

> Does this strategy beat buy-and-hold on risk-adjusted return, measured on data it was never tuned on, after realistic costs?

A smaller, true result beats a larger, overfitted one. Report failures plainly.

---

## 1. Hard rules (never break these)

1. **No look-ahead.** A decision may only use bars that have fully closed. Never read a price, indicator value or rating dated after the decision time.
2. **No leverage, no shorts.** Long or cash only. Total portfolio weight must never exceed 1.0.
3. **Use the Coinbase brokerage model with a cash account.** Real fees must be charged. Never set fees to zero.
4. **Never tune on the out-of-sample period** (2023-01-01 onward). Run it **once**, with frozen parameters, at the end.
5. **Do not add rules, indicators or filters** that are not in this document. If you think one would help, list it under "Proposed changes" in your report. Do not build it.
6. **Do not report a number you did not get from a backtest run.** Do not estimate or round up.

---

## 2. Universe and data

| Item | Value |
|---|---|
| Assets | `BTCUSD`, `ETHUSD` (configurable via the `tickers` parameter) |
| Market | `Market.COINBASE` |
| Resolution | `Resolution.DAILY` |
| Account | `AccountType.CASH`, USD account currency |
| Starting cash | 100,000 USD |
| Benchmark | `BTCUSD` |
| Calendar | Crypto trades 7 days a week, so use **365** periods per year in every annualization |

---

## 3. Strategy rules (exact)

Each day, when a new daily bar closes for an asset, compute that asset's target weight.

**Let:**
- `C` = the list of daily closes for the asset, oldest first, ending with the bar that just closed.
- `n` = the number of assets in the universe (2 by default).

**Step 1 — Trend filter.**
```
SMA = mean of the last `lookback` closes (including today's)
in_trend = C[-1] > SMA          # strictly greater
```
If there are fewer than `lookback` closes, the target is 0.

**Step 2 — Volatility estimate.**
```
r_i = C[i] / C[i-1] - 1     for the last `vol_window` returns (needs vol_window + 1 closes)
vol = sample std dev of r (divide by N-1) * sqrt(365)
```
If there are fewer than `vol_window + 1` closes, or `vol == 0`, the target is 0.

**Step 3 — Raw weight.**
```
budget = vol_target / n
raw_weight = budget / vol    if in_trend
raw_weight = 0               otherwise
```
Each asset gets an equal share of the risk budget. This deliberately ignores correlation between assets, so the realized volatility of the book will be at or below `vol_target`. That is intended. Do not "fix" it.

**Step 4 — Gross cap.**
```
gross = sum of raw weights across assets
if gross > max_gross: scale every weight by max_gross / gross
```
Only ever scale down, never up.

**Step 5 — Agent rating filter (optional, Section 6).** Multiply each weight by that asset's live rating multiplier.

---

## 4. Execution rules

1. **Timing.** Weights are computed from the bar that just closed. Orders are placed after that and fill on later data. The algorithm must never trade at a price it used to make the decision.
2. **Process sells before buys,** so the cash from sells is available for the buys. Sort assets by `target - current_weight`, ascending.
3. **Exit.** If the target is 0 and the asset is held, call `liquidate(symbol)`. This always closes the whole position, regardless of the band.
4. **Rebalance band.** If the target is above 0, trade only when `|target - current_weight| > band`. Otherwise do nothing. `current_weight = holdings_value / total_portfolio_value`.
5. **Order type.** Use `set_holdings(symbol, target)`.
6. **Cash buffer.** Set `self.settings.free_portfolio_value_percentage = 0.02` so fees never make an order exceed the cash balance in a cash account.
7. **Warm-up.** Seed each asset's close history from `self.history(...)` in `initialize`, so trading can start on the first day. If you use `set_warm_up` instead, make sure no orders are placed while warming up.

---

## 5. Parameters

Expose every one of these with `self.get_parameter(name, default)`. Hard-code nothing else.

| Name | Default | Allowed range | Meaning |
|---|---|---|---|
| `tickers` | `BTCUSD,ETHUSD` | Coinbase USD pairs | Universe |
| `start` | `2018-01-01` | — | Backtest start |
| `end` | `2026-12-01` | — | Backtest end |
| `lookback` | `100` | 20–200 | SMA length, in days |
| `vol_target` | `0.20` | 0.05–0.60 | Annual volatility target for the whole book |
| `vol_window` | `30` | 10–90 | Days of returns for the volatility estimate |
| `max_gross` | `1.0` | 0.1–1.0 | Total weight cap. **Never above 1.0** |
| `band` | `0.05` | 0–0.20 | Minimum weight change that triggers a rebalance |
| `rating_max_age` | `30` | 1–90 | Days an agent rating stays in force |
| `cash` | `100000` | — | Starting USD |

---

## 6. Agent rating filter (optional)

The ratings come from a separate LLM research system (TradingAgents). This feature tests whether they add value.

**Input.** A CSV stored in the QuantConnect Object Store under the key `ratings.csv`:
```
date,ticker,rating
2026-01-05,BTCUSD,Sell
2026-01-12,BTCUSD,Hold
```
- `date` is `YYYY-MM-DD`. It is the day the rating was made, using information up to that day's close.
- `ticker` must match the QuantConnect symbol value. Remove any `-` or `/` (`BTC-USD` becomes `BTCUSD`).
- `rating` is one of the values in the table below, case-insensitive. Skip any other value (such as `REVIEW`) silently.

**Multipliers:**

| Rating | Multiplier |
|---|---|
| Buy | 1.0 |
| Overweight | 1.0 |
| Hold | 1.0 |
| Underweight | 0.5 |
| Sell | 0.0 |

**Rules:**
1. On each day, use the latest rating dated **on or before** the date of the bar being processed.
2. A daily bar delivered at midnight on day D covers day D-1. So the "as-of" date is `(self.time - 1 day).date()`.
3. A rating older than `rating_max_age` days has expired, and the multiplier is 1.0.
4. If there is no file, or no rating for an asset, the multiplier is 1.0. The strategy must run unchanged.
5. The filter can only reduce or remove a position. It must never increase one.

---

## 7. Validation protocol (do this in order)

### Phase A — Build and smoke test
1. Implement Sections 2–5 without the rating filter.
2. Backtest 2018-01-01 to 2022-12-31.
3. Check the sanity points in Section 9. If any fails, debug before going further.

### Phase B — In-sample robustness (2018-01-01 → 2022-12-31 only)
1. Run `lookback` = 20, 50, 100, 150, 200, with everything else at defaults.
2. Record Sharpe, CAGR, max drawdown and number of trades for each.
3. **Pass condition:** the Sharpe ratios of neighbouring lookbacks are within about 0.3 of each other. If only one lookback works, report the strategy as **fragile**.
4. **Keep `lookback = 100`** for the next phases unless the robustness table clearly shows it is an outlier. Do not pick the single best value.

### Phase C — Out-of-sample (one run)
1. Freeze all parameters.
2. Backtest 2023-01-01 to the latest available date. Run it **once**.
3. Also run buy-and-hold over the same period: 50/50 BTC/ETH, rebalanced only when a weight drifts more than 5% from target, with the same brokerage model.

### Phase D — Walk-forward (if feasible)
1. Use rolling windows: train on 3 years, then test on the next 6 months.
2. In each training window, choose the `lookback` from {20, 50, 100, 150, 200} with the highest Sharpe. Trade only the following 6 months with it.
3. Join the test windows together and report them as one out-of-sample record.
4. If you can't do this within one algorithm (for example by running the candidate lookbacks side by side and switching between them on a schedule), report that it was skipped and why. Don't fake it.

### Phase E — Agent filter
1. Repeat Phase C with `ratings.csv` in the Object Store.
2. Compare it with Phase C without the file, over the same dates.
3. **The agents add value only if** the out-of-sample Sharpe improves **and** max drawdown does not get worse. Otherwise, recommend not using them.

---

## 8. Required report

Deliver a single report with these sections:

1. **Metrics table**, with one row per run (Phase A/B in-sample, Phase C strategy, Phase C buy-and-hold, Phase D walk-forward, Phase E with agents). Columns: period, CAGR, annual volatility, Sharpe, Sortino, max drawdown, drawdown length in days, total fees paid, number of trades, average exposure.
2. **Robustness table** (Phase B).
3. **Calendar-year returns:** the strategy against buy-and-hold, for every year.
4. **Equity curve** and **drawdown chart**, strategy against benchmark.
5. **Verdict** in one paragraph: does the strategy pass the mission question? Use the out-of-sample numbers only.
6. **Deviations:** anything you implemented differently from this document, and why.
7. **Proposed changes:** ideas you did *not* build (Rule 5).

---

## 9. Sanity checks and reference numbers

These come from an independent Python implementation of the same rules: daily Yahoo Finance closes, a flat 0.15% cost per unit traded, and a 5% band. Your numbers **will differ somewhat**, because of different data, Coinbase's real fees and LEAN's fill model. Treat a large difference as a signal to look for a bug.

| Run | Period | CAGR | Vol | Sharpe | Max DD |
|---|---|---|---|---|---|
| Strategy, in-sample | 2018-04 → 2022-12 | +20.1% | 15% | 1.26 | −20.7% |
| Strategy, out-of-sample | 2023-01 → 2026-12 | +11.5% | 15% | 0.79 | −17.7% |
| Buy & hold, in-sample | 2018-04 → 2022-12 | +27.6% | 78% | 0.71 | −81.1% |
| Buy & hold, out-of-sample | 2023-01 → 2026-12 | +18.9% | 53% | 0.59 | −68.6% |

In-sample robustness, Sharpe by lookback: 20d 1.20 · 50d 1.29 · 100d 1.23 · 150d 1.35 · 200d 1.25.

**Investigate if any of these is true:**
- Realized annual volatility is above about 25%. The book targets 20% or less, so sizing is probably wrong.
- Average exposure is above about 50%. This is likely the same sizing bug.
- The strategy is long through most of 2018 or 2022. The trend filter or its timing is broken.
- Sharpe is above 2.0 on any multi-year window. Check for look-ahead first.
- Total fees are zero, or near zero. The brokerage model isn't applied.
- Insufficient-buying-power errors appear. Check the order sequencing and the cash buffer.

---

## 10. Known pitfalls in LEAN

- **`RollingWindow` is newest-first:** `window[0]` is the latest value. Reverse it before using the oldest-first math in Section 3.
- **Daily bar timestamps:** a daily bar's `end_time` is midnight *after* the session it covers. Account for this in the rating as-of date.
- **Warm-up orders:** never place orders while `self.is_warming_up` is true.
- **History indexing:** `self.history([...], n, Resolution.DAILY)` returns a multi-index DataFrame. Select by symbol, then the `close` column, in date order.
- **Cash account constraints:** you cannot sell what you don't hold, and fees come out of cash. Keep the 2% buffer.
- **Annualization:** use 365, not 252. Crypto trades every day.
- **Market orders on daily data:** expect fills on the next data point, not at the decision bar's close. That is correct. Don't try to "fix" it by filling at the close.
- **Partial bars:** never use the still-forming current-day bar.

---

## 11. Live deployment (only after Phase C passes)

1. Deploy to **Paper Trading** first, with the same code and parameters.
2. Add a **kill switch** (live only): if equity falls 25% below its peak, liquidate and stop trading until a human reviews it. Log the trigger.
3. Run paper trading for at least 2–3 months. Compare live fills, fees and position changes against a backtest of the same dates. Investigate any difference larger than fees and slippage would explain.
4. Only then connect a real Coinbase account, starting at 10–25% of the intended capital.

---

## 12. Definition of done

- [ ] The algorithm runs end to end with the defaults and no errors.
- [ ] Every parameter in Section 5 is exposed and works.
- [ ] All sanity checks in Section 9 pass, or every failure is explained.
- [ ] Phases A–C are complete; D and E are complete or marked skipped with a reason.
- [ ] The report in Section 8 is delivered with real backtest numbers.
- [ ] Nothing in Section 1 was violated.

---

## Appendix A — Reference implementation

This algorithm already implements Sections 2–6, and it is unit-tested to size positions exactly like the reference Python backtester. Start from it. Review it against this document, fix anything that disagrees, and list each fix under "Deviations."

```python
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
```
