"""Download MT5 price history and symbol specs for the backtester.

Run where the MT5 terminal is logged in (the Docker container, or a Windows PC):

    python -m backtest.fetch_data --days 365
    python -m backtest.fetch_data --days 730 --h4-days 5000   # long H4 history for the AI

Writes backtest_data/history/<SYMBOL>_<TF>.csv and backtest_data/meta.json.
Only closed candles are saved. H1 and M15 cover --days; H4 covers --h4-days
(the broker keeps H4 much further back, and the H4 backtest and AI training
use it when it reaches further than the H1 file).
"""
import argparse
import json
import os
import time
from datetime import datetime, timedelta

import MetaTrader5 as mt5
import pandas as pd

from config.settings import SYMBOLS, MT5_PATH
from trading.trade_filters import server_now

DATA_DIR = os.getenv("BACKTEST_DIR", "backtest_data")
HISTORY_DIR = os.path.join(DATA_DIR, "history")
SPEC_FIELDS = (
    "point", "digits", "trade_tick_value", "trade_tick_size", "trade_contract_size",
    "volume_min", "volume_max", "volume_step", "currency_base", "currency_profit",
)
TIMEFRAMES = {"H1": (mt5.TIMEFRAME_H1, 3600), "M15": (mt5.TIMEFRAME_M15, 900),
              "H4": (mt5.TIMEFRAME_H4, 14400)}
COLUMNS = ["time", "open", "high", "low", "close", "tick_volume", "spread"]


def _download(symbol, timeframe, start, end, expected):
    """copy_rates_range, retried while the terminal pulls history from the server."""
    rates = None
    for _ in range(4):
        rates = mt5.copy_rates_range(symbol, timeframe, start, end)
        if rates is not None and len(rates) >= expected * 0.5:
            break
        time.sleep(3)
    return rates


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=365, help="history length (default 365)")
    parser.add_argument("--h4-days", type=int,
                        help="H4 history length (default: same as --days)")
    parser.add_argument("--symbols", help="comma-separated subset of SYMBOLS")
    args = parser.parse_args()
    days_for = {"H1": args.days, "M15": args.days, "H4": args.h4_days or args.days}

    if not (mt5.initialize(path=MT5_PATH) if MT5_PATH else mt5.initialize()):
        raise SystemExit(f"MT5 not reachable: {mt5.last_error()}")
    account = mt5.account_info()
    symbols = args.symbols.split(",") if args.symbols else SYMBOLS
    os.makedirs(HISTORY_DIR, exist_ok=True)

    end = datetime.now() + timedelta(days=1)
    specs = {}
    for symbol in symbols:
        mt5.symbol_select(symbol, True)
        info = mt5.symbol_info(symbol)
        if info is None:
            print(f"!! {symbol}: not available on this broker, skipped")
            continue
        specs[symbol] = {f: getattr(info, f) for f in SPEC_FIELDS}
        for name, (timeframe, seconds) in TIMEFRAMES.items():
            days = days_for[name]
            start = end - timedelta(days=days + 1)
            expected = days * 86400 / seconds * 5 / 7
            rates = _download(symbol, timeframe, start, end, expected)
            if rates is None or len(rates) == 0:
                print(f"!! {symbol} {name}: no data ({mt5.last_error()})")
                continue
            df = pd.DataFrame(rates)
            df["time"] = pd.to_datetime(df["time"], unit="s")
            df = df.iloc[:-1][COLUMNS]  # the last bar is still forming
            df.to_csv(os.path.join(HISTORY_DIR, f"{symbol}_{name}.csv"), index=False)
            print(f"   {symbol} {name}: {len(df)} bars "
                  f"{df['time'].iloc[0]:%Y-%m-%d} .. {df['time'].iloc[-1]:%Y-%m-%d %H:%M}")

    meta_path = os.path.join(DATA_DIR, "meta.json")
    now_server = server_now()
    offset = round((datetime.now() - now_server).total_seconds() / 3600) if now_server else None
    if offset is None or abs(offset) > 14:
        # market closed (weekend/holiday): the newest tick is old, so the
        # server clock is unknown; keep the offset measured on a trading day
        try:
            with open(meta_path, encoding="utf-8") as f:
                offset = json.load(f)["local_minus_server_hours"]
        except (OSError, ValueError, KeyError):
            offset = 0
        print(f"!! market closed, server clock unknown: keeping local = server {offset:+d} h "
              "(re-fetch on a trading day if that is wrong)")
    meta = {
        "fetched": datetime.now().isoformat(timespec="seconds"),
        "days": args.days,
        "h4_days": days_for["H4"],
        "broker": account.company if account else "",
        "account_currency": account.currency if account else "USD",
        # sessions/blackouts are local time, candles are server time
        "local_minus_server_hours": offset,
        "specs": specs,
    }
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    print(f"Saved {len(specs)} symbols to {DATA_DIR} "
          f"(local time = server time {offset:+d} h)")
    mt5.shutdown()


if __name__ == "__main__":
    main()
