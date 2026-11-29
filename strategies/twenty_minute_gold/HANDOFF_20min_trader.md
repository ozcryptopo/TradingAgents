# Handoff: 20-Minute Trader backtest (QuantConnect)

**Project:** GoldDowDivergence on QuantConnect, https://www.quantconnect.com/project/40117627
**Current code:** `main_v8.py` (attached). Paste it over `main.py` in the project.

## Rules for whoever picks this up
- Run backtests only (▶). Never use ⚡ Go Live, connect a brokerage, change billing or subscriptions, or Make Public.
- If anything asks for payment or an upgrade, stop and tell Oi.
- Don't use QuantConnect's Optimization feature. It can cost credits. Run single backtests instead.

## The strategy (Jeremy Russell, "20-Minute Trader")
- Watch a stock and an index on 1-second charts from 9:30 to 9:50 a.m. New York time.
- On the way down, both lines move together.
- At the bottom, the **index jumps first** while the stock still sits at its low.
- The stock follows within 1–2 seconds, and then both run up.
- Buy the stock (he uses calls). Sell within minutes. He's done by 9:50.
- He never explains his exit ("tricks to see when it's about to reverse").

## How v8 codes it (`rule = jump`)
It buys when all of these are true:
1. The index is up ≥ `jump_pct`% from its lowest point in the last `jump_sec` seconds.
2. That low is within `near_pct`% of the index's post-9:30 low.
3. The stock is within `near_pct`% of its own post-9:30 low.
4. The stock is up no more than `lag_tol`% over those same seconds, so it hasn't followed yet.
5. The index is ahead of the stock in % change since 9:30.

Other details:
- **Order timing:** the order goes in 1 second after the signal, a deliberately pessimistic fill.
- **Position size:** about `dollars` ($10,000) worth of shares.
- **Stop:** below the recent low, with at least `min_ticks` cents of room.
- **Always exits:** at the stop, after `max_hold_sec`, or at 9:50.

**Exit styles (`exit_mode`):**

| Value | Sells when |
|---|---|
| `fixed` | The target at `rr` × risk is hit |
| `trail` | Price falls `trail_pct`% from its best since entry |
| `gap` | The stock's % change catches up to the index's |
| `stall` | The index makes no new high for `stall_sec` seconds |
| `mirror` | The entry in reverse: the index drops `jump_pct`% while the stock is still near its high |

For any exit other than `fixed`, set `rr = 50` so the limit target never gets in the way.

## Current parameters in QuantConnect
| Parameter | Value |
|---|---|
| `mode` | equity |
| `stock` | AAPL |
| `index` | DIA |
| `rule` | jump |
| `long_only` | 1 |
| `exit_mode` | gap |
| `rr` | 50 |
| `jump_pct` | 0.05 |
| `lookback_sec` | 120 |
| `min_ticks` | 20 |
| `max_trades` | 5 |
| `max_hold_sec` | 1200 |
| `costs` | 1 |
| `session_start` / `session_end` | 09:30 / 09:50 |
| `start` / `end` | 2026-08-03 / 2026-08-14 (two-week test window) |

Defaults in code that aren't set as parameters:

| Parameter | Default |
|---|---|
| `jump_sec` | 10 |
| `near_pct` | 0.05 |
| `lag_tol` | 0.01 |
| `trail_pct` | 0.12 |
| `stall_sec` | 25 |
| `dollars` | 10000 |

QuantConnect's data ends on 2026-08-28.

## Results so far (all include fees and slippage)
**Index-jumps-first v7 (`rule = lead`), NVDA vs QQQ, Nov 2025 – Aug 2026:**
−$281 (−2.8%), 47% win rate, about $190 in fees.

**v8, AAPL vs DIA, Nov 2025 – Aug 2026.** Each run made about 140 trades and paid about $280 in fees.

| Exit | Net | Return |
|---|---|---|
| `gap` | −$820 | −8.2% |
| `trail` | −$907 | −9.1% |
| `fixed` (rr 2) | −$955 | −9.6% (20% win rate) |
| `stall` | −$972 | −9.7% |
| `mirror` | −$1,006 | −10.1% |

**What this means:** every exit loses about the same amount, so the entry is the problem. A 0.05% index jump fires far too often, and the stock usually keeps falling after the buy.

**Earlier gold-futures work (MGC vs YM, v1–v6):** all lost money, except one slow "lead" run in Sep–Oct 2025: +$297 (+3%). That result didn't hold in other months.

## Rule written down before the out-of-sample test (v11)
These traits come from the big winning days in Jun–Jul 2026: Jun 11, 24, 25 and 26.

| Trade | Apple's move in the 10 s before entry | Dow's lead since 9:30 | Result |
|---|---|---|---|
| Winners | 0% to −0.12% (lagging) | 0.5–1.1% | Closed on "gap closed" or at 9:50 |
| Losers | −0.19% to −0.31% (Apple selling off) | Usually smaller | Stopped out within seconds |

**Hypothesis:** only buy when Apple is lagging, not crashing.

| Parameter | Value | Meaning |
|---|---|---|
| `stk_min` | −0.15 | Apple's 10-second move must be ≥ −0.15% (and ≤ `lag_tol` 0.01%) |
| `min_lead` | 0.3 | The Dow must lead Apple by > 0.3% since 9:30 |
| `dip_pct` | 0 (off) | Oi's idea, not yet tested: require the index itself to have dipped |
| `need_stk_low` | 1 (on) | Oi's idea, not yet tested: set to 0 to drop the "Apple near its low" requirement |

**Test:** Nov 2025 – May 2026. That's out of sample, because the rule was picked from Jun–Jul. Compare against the baseline with these filters off. If the filtered run beats the baseline, the pattern is likely real. If not, Jun–Jul was a fluke.

The log line `JUMP ... idx= stk= gap= lead=` records each trade's numbers.

## Next steps (in progress)
1. **Two-week sweep of `jump_pct`:** 0.05 → 0.08 → 0.10 → 0.15 → 0.20. Look for the level where the win rate and net profit peak.
2. **Add confirmation:** wait for the stock to tick up a few cents after the jump before buying.
3. **Cap trades:** try `max_trades = 1`.
4. **Check the best setting on other periods.** It must hold on months it wasn't tuned on, or it's curve-fit.
5. **Try other pairs:** a mid-size QQQ stock, or a Dow stock vs DIA. NVDA is a big chunk of QQQ, which muddies "index moves first."

## Editing tips (QuantConnect web editor)
- **Auto-indent:** the editor adds its own indentation. Type one line at a time: press `Escape End Escape Return shift+Home`, then type the line with its full indentation.
- **Brackets:** typing an unclosed `(` makes the editor add `)` at the end of the line. Delete the extra `)`.
- **Editing a parameter:** hover over the row, click the pencil, change the value, and click Save. The panel often jumps back to the top after a save, so scroll down again.
