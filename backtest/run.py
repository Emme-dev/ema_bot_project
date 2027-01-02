"""Run a backtest on the history saved by backtest.fetch_data.

    python -m backtest.run                      # fixed stops, $1000, all filters
    python -m backtest.run --stops both         # compare fixed vs ATR stops
    python -m backtest.run --balance 16.82      # your real account size
    python -m backtest.run --days 90 --symbols EURUSDm,GBPUSDm
    python -m backtest.run --strategies ema_pullback --start 2026-07-01
    python -m backtest.run --stops atr --timeframe H1,H4 --sl-mult 1,1.5,2 --rr 1.5,2
                                                # grid: every combination, one table

Results go to backtest_data/results/<time>-<stops>/: trades.csv (every
simulated trade with its conditions), equity.csv, summary.json.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import MetaTrader5 as mt5
import pandas as pd

import strategies.base as strategy_base
from ai.model import WinModel
from config.settings import SIGNAL_TIMEFRAME
from backtest.engine import Backtest, Config, breakdown, resample, summarize

DATA_DIR = os.getenv("BACKTEST_DIR", "backtest_data")


def load(symbols_filter=None):
    meta_path = os.path.join(DATA_DIR, "meta.json")
    if not os.path.exists(meta_path):
        raise SystemExit(f"No data in {DATA_DIR}. Run first:  python -m backtest.fetch_data")
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    specs = {s: SimpleNamespace(**v) for s, v in meta["specs"].items()}
    h1, m15, h4 = {}, {}, {}
    for symbol in specs:
        if symbols_filter and symbol not in symbols_filter:
            continue
        for name, store in (("H1", h1), ("M15", m15), ("H4", h4)):
            path = os.path.join(DATA_DIR, "history", f"{symbol}_{name}.csv")
            if os.path.exists(path):
                store[symbol] = pd.read_csv(path, parse_dates=["time"])
    return meta, specs, h1, m15, h4


def trim_sparse_start(df, days=14, min_share=0.5):
    """Drop the start of a history file until its candles are as dense as the
    timeframe says. Exness serves its pre-2021 "H4" history as about one candle
    a day (daily data), which must not pass for H4 candles."""
    if len(df) < 2:
        return df
    step = df["time"].diff().median()
    expected = pd.Timedelta(days=days) / step * 5 / 7          # weekdays only
    counts = df.set_index("time")["close"].rolling(f"{days}D").count().to_numpy()
    sparse = (counts < expected * min_share).nonzero()[0]
    sparse = sparse[sparse < len(df) - 1]
    if len(sparse) and df["time"].iloc[sparse[-1]] - df["time"].iloc[0] > pd.Timedelta(days=days):
        return df.iloc[sparse[-1] + 1:].reset_index(drop=True)
    return df


def fill_missing_spread(df):
    """Older broker history records spread 0 (Exness: before 2021). Trading was
    never free, so those candles get the symbol's typical (median) spread."""
    recorded = df["spread"] > 0
    if not recorded.any() or recorded.all():
        return df
    missing = ~recorded & (df.index < recorded.idxmax())   # only the gap before records start
    df = df.copy()
    df.loc[missing, "spread"] = int(df.loc[recorded, "spread"].median())
    return df


def candles(tf, h1, h4):
    """Signal candles per symbol: the downloaded H4 file when it reaches further
    back than H1 (it is the same candles, over more years), else built from H1."""
    out = {}
    for symbol, df in h1.items():
        native = h4.get(symbol) if tf == "H4" else None
        if native is not None:
            native = trim_sparse_start(native)
        if native is not None and len(native) and native["time"].iloc[0] < df["time"].iloc[0]:
            out[symbol] = fill_missing_spread(native)
        else:
            out[symbol] = resample(df, tf)
    return out


def run_name(stop_mode, timeframe="H1", sl_mult=None, rr=None):
    parts = [timeframe, stop_mode]
    if stop_mode == "atr" and sl_mult:
        parts.append(f"sl{sl_mult:g}")
    if rr:
        parts.append(f"rr{rr:g}")
    return "-".join(parts)


def _floats(text):
    return [float(x) for x in text.split(",")] if text else [None]


def _fmt(v, suffix=""):
    return "-" if v is None else f"{v}{suffix}"


def print_table(title, rows, first="name"):
    print(f"\n{title}")
    head = (f"  {first:<20}{'trades':>7}{'win%':>7}{'PF':>6}{'exp R':>8}{'spread R':>9}"
            f"{'net':>11}{'maxDD%':>8}{'TP/SL':>10}")
    print(head)
    print("  " + "-" * (len(head) - 2))
    for r in rows:
        print(f"  {str(r.get('name', '')):<20}{r['trades']:>7}{_fmt(r['win_rate']):>7}"
              f"{_fmt(r['profit_factor']):>6}{_fmt(r['expectancy_r']):>8}{_fmt(r.get('spread_r')):>9}"
              f"{r['net']:>11.2f}{r['max_drawdown_pct']:>8}{str(r['tp']) + '/' + str(r['sl']):>10}")


def run_one(meta, specs, bars, m15, args, stop_mode, timeframe="H1", sl_mult=None, rr=None,
            cache=None):
    cfg = Config(balance=args.balance, stop_mode=stop_mode, use_filters=not args.no_filters,
                 strategies=args.strategies.split(",") if args.strategies else None,
                 start=args.start, end=args.end, timeframe=timeframe, sl_mult=sl_mult, rr=rr,
                 max_daily_trades=args.max_daily_trades, ai_model=args.ai,
                 ai_min_edge=args.ai_min_edge,
                 commission_per_lot=args.commission, currency=meta.get("account_currency", "USD"),
                 local_minus_server_hours=meta.get("local_minus_server_hours", 0))
    bt = Backtest(bars, m15, specs, cfg, cache)
    name = run_name(stop_mode, timeframe, sl_mult, rr)
    started = time.time()

    def progress(step, total):
        print(f"\r   {name}: {100 * step / total:5.1f}%", end="", file=sys.stderr, flush=True)

    trades = bt.run(progress)
    print(f"\r   {name}: done in {time.time() - started:.0f}s        ", file=sys.stderr)

    summary = summarize(trades, args.balance)
    result = {
        "config": dict(vars(cfg), ai_model=args.ai_model), "summary": summary, "signals": bt.signals,
        "by_strategy": breakdown(trades, "strategy", args.balance),
        "by_symbol": breakdown(trades, "symbol", args.balance),
        "rejections": dict(bt.rejections.most_common()),
    }
    label = (args.strategies or "all").replace(",", "+")[:40]
    if args.dataset:
        label += "-dataset"
    if args.ai:
        label += f"-ai{args.ai_min_edge:g}"
    out = os.path.join(DATA_DIR, "results", f"{datetime.now():%Y%m%d-%H%M%S}-{name}-{label}")
    os.makedirs(out, exist_ok=True)
    pd.DataFrame(trades).to_csv(os.path.join(out, "trades.csv"), index=False)
    pd.DataFrame(bt.equity_curve).to_csv(os.path.join(out, "equity.csv"), index=False)
    with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, default=str)
    result["out"] = out
    return result


def main():
    parser = argparse.ArgumentParser(description="Backtest the bot on saved MT5 history")
    parser.add_argument("--stops", choices=["fixed", "atr", "both"], default="fixed")
    parser.add_argument("--balance", type=float, default=1000.0, help="starting balance (default 1000)")
    parser.add_argument("--days", type=int, help="trade only the last N days of the saved history")
    parser.add_argument("--start", help="trade only from this date (YYYY-MM-DD)")
    parser.add_argument("--end", help="trade only until this date (YYYY-MM-DD)")
    parser.add_argument("--strategies", help="comma-separated, e.g. ema_pullback,engulfing "
                                             "(default: ENABLED_STRATEGIES in settings)")
    parser.add_argument("--symbols", help="comma-separated subset")
    parser.add_argument("--no-filters", action="store_true",
                        help="disable time/spread/position-limit/risk-guard/loss-limit rules")
    parser.add_argument("--commission", type=float, default=0.0, help="round-trip commission per lot")
    parser.add_argument("--timeframe", default=SIGNAL_TIMEFRAME,
                        help="H1, H4 or both as H1,H4 (default SIGNAL_TIMEFRAME; "
                             "H4 is built from the H1 history)")
    parser.add_argument("--sl-mult", help="ATR stop multiple(s), e.g. 1.0,1.5,2.0 "
                                          "(default ATR_SL_MULT)")
    parser.add_argument("--rr", help="take-profit as a multiple of the stop, e.g. 1.5,2 "
                                     "(default REWARD_RISK)")
    parser.add_argument("--max-daily-trades", type=int, help="override MAX_DAILY_TRADES")
    parser.add_argument("--dataset", action="store_true",
                        help="training data for the AI filter: every signal the strategy rules "
                             "accept, without filters or the daily cap")
    parser.add_argument("--ai-model", help="trained model JSON (from ai.train): skip trades it "
                                           "rates below --ai-min-edge")
    parser.add_argument("--ai-min-edge", type=float, default=0.0,
                        help="minimum predicted expected R to take a trade (default 0)")
    args = parser.parse_args()
    if args.dataset:
        args.no_filters, args.max_daily_trades = True, args.max_daily_trades or 10_000
    args.ai = WinModel.load(args.ai_model) if args.ai_model else None

    strategy_base.log_message = lambda *a, **k: None   # keep the live bot's log clean
    meta, specs, h1, m15, h4 = load(args.symbols.split(",") if args.symbols else None)
    mt5.symbol_info = lambda s: specs.get(s)            # strategies read pip sizes through this
    if not h1:
        raise SystemExit("No H1 history found for the selected symbols.")
    timeframes = args.timeframe.upper().split(",")
    bars_by_tf = {tf: candles(tf, h1, h4) for tf in timeframes}

    first = min(df["time"].iloc[0] for bars in bars_by_tf.values() for df in bars.values())
    last = max(df["time"].iloc[-1] for df in h1.values())
    if args.days:
        args.start = str((last - timedelta(days=args.days)).date())
    first = max(first, pd.Timestamp(args.start)) if args.start else first
    last = min(last, pd.Timestamp(args.end)) if args.end else last
    print(f"Backtest {first:%Y-%m-%d} .. {last:%Y-%m-%d}  |  {len(h1)} symbols  |  "
          f"start {args.balance:.2f} {meta.get('account_currency', 'USD')}  |  "
          f"filters {'off' if args.no_filters else 'on'}  |  "
          f"strategies {args.strategies or 'all enabled'}  |  data from {meta.get('broker', '?')}")

    modes = ["fixed", "atr"] if args.stops == "both" else [args.stops]
    runs = []
    for tf in timeframes:
        for mode in modes:
            if mode == "fixed":
                runs.append((tf, mode, None, None))   # fixed pips: TP from SYMBOL_SETTINGS
            else:
                runs += [(tf, mode, sl, rr) for sl in _floats(args.sl_mult) for rr in _floats(args.rr)]

    results, caches = {}, {}
    for tf, mode, sl, rr in runs:
        name = run_name(mode, tf, sl, rr)
        results[name] = run_one(meta, specs, bars_by_tf[tf], m15, args, mode, tf, sl, rr,
                                caches.setdefault(tf, {}))

    grid = len(results) > 2
    for name, r in results.items():
        if grid:
            continue
        print(f"\n=== {name.upper()}  ({r['signals']} signals)")
        print_table("Overall", [dict(r["summary"], name="all trades")])
        print_table("By strategy", r["by_strategy"], "strategy")
        print_table("By symbol", r["by_symbol"], "symbol")
        top = list(r["rejections"].items())[:8]
        print("\n  Most common reasons a signal was not traded: "
              + ", ".join(f"{k} {v}" for k, v in top))
        print(f"  Saved: {r['out']}")

    if len(results) > 1:
        rows = [dict(r["summary"], name=n) for n, r in results.items()]
        print_table("COMPARISON", rows, "run")
        if grid:
            path = os.path.join(DATA_DIR, "results", f"grid-{datetime.now():%Y%m%d-%H%M%S}-"
                                f"{(args.strategies or 'all').replace(',', '+')[:40]}.csv")
            pd.DataFrame(rows).to_csv(path, index=False)
            print(f"\n  Grid saved: {path}  (each run's trades in its own folder)")
    print("\nwin% = trades won | PF = profit factor (>1 profitable) | exp R = average result per trade "
          "in units of risk | maxDD% = worst drop from a peak")


if __name__ == "__main__":
    main()
