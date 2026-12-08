# QuantConnect version of the trend strategy

`trend_vol_target/main.py` is the strategy from `tradingagents quant-backtest`, written as a QuantConnect LEAN algorithm. The rules are the same: hold a coin while it is above its moving average, size each position to a share of a volatility target, use no leverage, and skip rebalances smaller than the band. `tests/test_quantconnect_algorithm.py` checks that it sizes positions exactly as the local backtester does.

## Run it in the QuantConnect cloud

Daily crypto data is free in the cloud.

1. Sign in at quantconnect.com and create a new **Python** algorithm.
2. Replace the project's `main.py` with `trend_vol_target/main.py`.
3. Click **Backtest**.

Or, with the LEAN CLI (`pip install lean`, then `lean login`):

```bash
lean cloud push --project quantconnect/trend_vol_target
lean cloud backtest trend_vol_target --open
```

## Parameters

Set these in the project's Parameters panel. You can also use them in QuantConnect's optimizer, but judge any optimized result on dates it was not tuned on.

| Name | Default | Meaning |
|---|---|---|
| `tickers` | `BTCUSD,ETHUSD` | Coinbase pairs, comma-separated |
| `start`, `end` | `2018-01-01`, `2026-12-01` | Backtest dates |
| `lookback` | `100` | Moving-average days |
| `vol_target` | `0.20` | Annual volatility the book aims for |
| `vol_window` | `30` | Days of returns behind the volatility estimate |
| `max_gross` | `1.0` | Cap on total weight; 1 means no leverage |
| `band` | `0.05` | Skip rebalances smaller than this weight |
| `rating_max_age` | `30` | Days an agent rating stays in force |
| `cash` | `100000` | Starting USD |

Fees come from QuantConnect's Coinbase brokerage model, so they are not set here.

To check out of sample, tune on `start=2018-01-01, end=2022-12-31`, then run once, unchanged, on `start=2023-01-01`.

## Add the agents' ratings

```bash
python quantconnect/export_ratings.py BTC-USD,ETH-USD --log <the Log path a backtest sweep printed>
```

Upload the `ratings.csv` this writes to the project's **Object Store** under the name `ratings.csv`. The algorithm then applies the ratings: a Sell closes the position, an Underweight halves it, and Buy, Overweight or Hold keeps it. Run the backtest with and without the file to see whether the ratings help.

## Paper and live trading

In the cloud, deploy the project as **Live Trading** with the Paper Trading brokerage first. Run it for a few months and compare its fills with the backtest before connecting a real Coinbase account.
