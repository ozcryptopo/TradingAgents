"""Export the agents' ratings to `ratings.csv` for the QuantConnect algorithm.

    python quantconnect/export_ratings.py BTC-USD,ETH-USD --log <memory log> --out ratings.csv

Then upload ratings.csv to your QuantConnect Object Store under that name.
"""

from __future__ import annotations

import argparse
import csv

from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.quant import ratings_from_memory_log


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tickers", help="Comma-separated tickers as the agents ran them, e.g. BTC-USD")
    parser.add_argument("--log", default=DEFAULT_CONFIG["memory_log_path"], help="Memory log to read")
    parser.add_argument("--out", default="ratings.csv", help="CSV to write")
    args = parser.parse_args()

    count = 0
    with open(args.out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "ticker", "rating"])
        for ticker in (t.strip() for t in args.tickers.split(",") if t.strip()):
            for date, rating in ratings_from_memory_log({"memory_log_path": args.log}, ticker).items():
                # QuantConnect names crypto pairs without the dash: BTC-USD is BTCUSD.
                writer.writerow([date.strftime("%Y-%m-%d"), ticker.upper().replace("-", ""), rating])
                count += 1
    print(f"Wrote {count} rating(s) to {args.out}")


if __name__ == "__main__":
    main()
