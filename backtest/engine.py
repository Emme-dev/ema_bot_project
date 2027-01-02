"""Event-driven backtest over the closed H1 (or H4) candles of all symbols together.

It replays history through the live bot's own code: the pattern detectors,
trend, session and strength rules (trading.signal_engine), the stop
calculation, lot sizing, risk guard, time/spread filters, open-position
limits, daily trade cap and daily loss limit.

Timing matches the live bot: a signal on the candle that closes at T is
filled at the open of the next candle (ask for buys, bid for sells, using
the recorded spread). Exits are checked on every later candle; when a
candle touches both SL and TP, the M15 candles inside it decide which came
first, and without them the stop-loss is assumed (pessimistic).

Simplifications: tick values are taken as constant (from the download
date), no slippage beyond the spread, no trailing stop and no swap.
"""
from collections import Counter
from dataclasses import dataclass

import pandas as pd
from datetime import timedelta

from config.settings import (
    BARS_TO_FETCH, DAILY_LOSS_LIMIT_PCT, MAX_DAILY_TRADES, MAX_OPEN_POSITIONS,
    MAX_POSITIONS_PER_CURRENCY, RISK_PERCENT, SYMBOLS,
)
from ai.features import signal_features
from ai.model import expected_r
from data.market_data_handler import get_trend_direction
from strategies.base import analyze_price_action_patterns
from trading.order_manager import lot_for_risk
from trading.session_manager import get_active_session, is_market_open
from trading.signal_engine import atr, choose_pattern, stop_distances
from trading.trade_filters import clock_reasons, risk_guard_reasons, spread_reasons

@dataclass
class Config:
    balance: float = 1000.0
    stop_mode: str = "fixed"           # "fixed" or "atr"
    use_filters: bool = True           # time, spread, position limits, risk guard, loss limit
    commission_per_lot: float = 0.0    # round trip, account currency
    local_minus_server_hours: int = 0
    currency: str = "USD"
    strategies: list = None            # None = ENABLED_STRATEGIES from settings
    start: object = None               # trade only signals in [start, end];
    end: object = None                 # earlier candles still warm up the indicators
    timeframe: str = "H1"              # "H1" or "H4" (H4 is built from the H1 history)
    sl_mult: float = None              # ATR stop multiple; None = ATR_SL_MULT
    rr: float = None                   # take-profit / stop; None = REWARD_RISK
    max_daily_trades: int = None       # None = MAX_DAILY_TRADES
    ai_model: object = None            # a trained ai.model.WinModel: skip low-edge trades
    ai_min_edge: float = 0.0           # minimum predicted expected R to take a trade


TIMEFRAME_STEP = {"H1": timedelta(hours=1), "H4": timedelta(hours=4)}


def resample(df, timeframe):
    """H1 candles -> H4 candles aligned on 00/04/08/12/16/20 server time."""
    if timeframe == "H1":
        return df
    rule = {"H4": "4h"}[timeframe]
    out = df.set_index("time").resample(rule, origin="start_day").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last",
         "tick_volume": "sum", "spread": "first"})
    return out.dropna(subset=["open"]).reset_index()


def _reason_key(reason):
    return reason.split(" (")[0]


class Backtest:
    def __init__(self, h1, m15, specs, config, cache=None):
        """h1/m15: {symbol: DataFrame}; specs: {symbol: info object}.

        h1 holds the candles of config.timeframe (already resampled for H4).
        cache: optional dict shared between runs on the same candles and
        strategies, so pattern detection is done once for a parameter grid.
        """
        self.cfg = config
        self.specs = specs
        self.step = TIMEFRAME_STEP[config.timeframe]
        self.cache = cache if cache is not None else {}
        self.symbols = [s for s in SYMBOLS if s in h1 and s in specs]
        self.h1 = {s: h1[s].reset_index(drop=True) for s in self.symbols}
        self.m15 = m15
        self.row = {s: {t: i for i, t in enumerate(df["time"])} for s, df in self.h1.items()}
        self.times = sorted({t for s in self.symbols for t in self.row[s]})
        if config.start is not None:
            config.start = pd.Timestamp(config.start)
        if config.end is not None:
            config.end = pd.Timestamp(config.end)

        self.balance = config.balance
        self.open = {}        # symbol -> position dict
        self.pending = {}     # symbol -> order to fill at the next candle's open
        self.trades = []
        self.equity_curve = []
        self.rejections = Counter()
        self.signals = 0

    # ------------------------------------------------------------ helpers
    def _currencies(self, symbol):
        info = self.specs[symbol]
        return {c for c in (info.currency_base, info.currency_profit) if c}

    def _correlation_reasons(self, symbol):
        held = list(self.open) + list(self.pending)
        reasons = []
        if len(held) >= MAX_OPEN_POSITIONS:
            reasons.append("max_open_positions")
        exposure = Counter(c for s in held for c in self._currencies(s))
        if any(exposure[c] >= MAX_POSITIONS_PER_CURRENCY for c in self._currencies(symbol)):
            reasons.append("currency_exposure")
        return reasons

    def _money(self, symbol, price_move, lot):
        info = self.specs[symbol]
        return price_move / info.trade_tick_size * info.trade_tick_value * lot

    def _floating(self, symbol, pos, bar):
        spread = bar["spread"] * self.specs[symbol].point
        exit_price = bar["close"] if pos["dir"] == 1 else bar["close"] + spread
        return self._money(symbol, (exit_price - pos["entry"]) * pos["dir"], pos["lot"])

    # --------------------------------------------------------------- exits
    def _first_hit(self, symbol, pos, bar_time):
        """SL or TP, when one candle touched both: ask the M15 candles.
        Without M15 data for that candle (older history) it counts as SL."""
        m15 = self.m15.get(symbol)
        if m15 is not None:
            inside = m15[(m15["time"] >= bar_time) & (m15["time"] < bar_time + self.step)]
            point = self.specs[symbol].point
            for _, b in inside.iterrows():
                hit = self._hits(pos, b, point)
                if hit:
                    pos["exit_check"] = "m15"
                    return hit[0]
        pos["exit_check"] = "unresolved"
        return "SL"

    @staticmethod
    def _hits(pos, bar, point):
        """Which exits a candle touches; bars are bid prices, sells exit on ask."""
        spread = bar["spread"] * point
        if pos["dir"] == 1:
            low, high = bar["low"], bar["high"]
        else:
            low, high = bar["low"] + spread, bar["high"] + spread
        hits = []
        if (pos["dir"] == 1 and low <= pos["sl"]) or (pos["dir"] == -1 and high >= pos["sl"]):
            hits.append("SL")
        if (pos["dir"] == 1 and high >= pos["tp"]) or (pos["dir"] == -1 and low <= pos["tp"]):
            hits.append("TP")
        return hits

    def _check_exit(self, symbol, pos, bar, bar_time):
        point = self.specs[symbol].point
        spread = bar["spread"] * point
        open_px = bar["open"] if pos["dir"] == 1 else bar["open"] + spread
        # Gap through a level at the open: filled at the open price
        if (open_px - pos["sl"]) * pos["dir"] <= 0:
            return "SL", open_px
        if (open_px - pos["tp"]) * pos["dir"] >= 0:
            return "TP", open_px
        hits = self._hits(pos, bar, point)
        if not hits:
            return None
        outcome = hits[0] if len(hits) == 1 else self._first_hit(symbol, pos, bar_time)
        return outcome, pos["sl"] if outcome == "SL" else pos["tp"]

    def _close(self, symbol, pos, outcome, price, when):
        move = (price - pos["entry"]) * pos["dir"]
        pnl = self._money(symbol, move, pos["lot"]) - self.cfg.commission_per_lot * pos["lot"]
        self.balance += pnl
        trade = dict(pos["record"], exit_time=when, exit_price=round(price, 6), outcome=outcome,
                     exit_check=pos.get("exit_check", "bar"),
                     r_multiple=round(move / pos["sl_dist"], 3), pnl=round(pnl, 2),
                     balance=round(self.balance, 2))
        self.trades.append(trade)

    # ----------------------------------------------------------- decisions
    def _decide(self, symbol, i, decision_time, local_time):
        df = self.h1[symbol]
        window = df.iloc[i - BARS_TO_FETCH + 1:i + 1]
        key = (symbol, i)
        if key not in self.cache:
            found = analyze_price_action_patterns(window, symbol, self.cfg.strategies)
            self.cache[key] = (found, get_trend_direction(window) if found else None,
                               atr(window) if found else None)
        patterns, trend, atr_value = self.cache[key]
        if not patterns:
            return
        self.signals += 1

        session = get_active_session(local_time)
        chosen, reasons = choose_pattern(patterns, trend, symbol, session)
        if chosen is None:
            self.rejections.update(_reason_key(r) for r in reasons)
            return

        info = self.specs[symbol]
        sl_dist, tp_dist = stop_distances(symbol, window, info, self.cfg.stop_mode,
                                          self.cfg.sl_mult, self.cfg.rr)
        next_row = df.iloc[i + 1] if i + 1 < len(df) else df.iloc[i]
        spread = next_row["spread"] * info.point
        weight = min(chosen["weighted_strength"], 2.0)
        lot = lot_for_risk(self.balance * RISK_PERCENT / 100 * weight, sl_dist, info)
        risk = self._money(symbol, sl_dist, lot)

        if self.cfg.use_filters:
            blocked = (clock_reasons(decision_time) + self._correlation_reasons(symbol)
                       + spread_reasons(sl_dist, spread)
                       + risk_guard_reasons(risk, self.balance, self.cfg.currency, lot))
            if blocked:
                self.rejections.update(_reason_key(r) for r in blocked)
                return

        features = signal_features(window, chosen, symbol, session, trend, spread, sl_dist) or {}
        ai = {}
        if self.cfg.ai_model is not None and features:
            p = float(self.cfg.ai_model.predict([features])[0])
            edge = expected_r(p, tp_dist / sl_dist)
            ai = {"ai_p": round(p, 4), "ai_edge": round(edge, 4)}
            if edge < self.cfg.ai_min_edge:
                self.rejections["ai_filter"] += 1
                return

        self.pending[symbol] = {
            "decided": df.at[i, "time"], "dir": 1 if chosen["signal"] == "buy" else -1,
            "sl_dist": sl_dist, "tp_dist": tp_dist, "lot": lot,
            "record": {
                "symbol": symbol, "strategy": chosen["strategy"], "pattern": chosen["type"],
                "direction": chosen["signal"], "signal_time": decision_time,
                "strength": round(chosen["strength"], 3),
                "weighted_strength": round(chosen["weighted_strength"], 3),
                "h1_trend": trend, "session": session, "hour": decision_time.hour,
                "weekday": decision_time.weekday(),
                "atr": atr_value, "sl_dist": sl_dist, "spread": spread,
                "sl_atr": round(sl_dist / atr_value, 3) if atr_value else None,
                "spread_sl": round(spread / sl_dist, 4) if sl_dist else None,
                "lot": lot, "risk": round(risk, 2), "rr": round(tp_dist / sl_dist, 3),
                **ai, **{f"f_{k}": v for k, v in features.items()},
            },
        }

    def _fill(self, symbol, bar, bar_time):
        order = self.pending.pop(symbol)
        if bar_time - order["decided"] != self.step:
            self.rejections["market_closed"] += 1   # next candle not right after: gap
            return False
        spread = bar["spread"] * self.specs[symbol].point
        entry = bar["open"] + spread if order["dir"] == 1 else bar["open"]
        self.open[symbol] = {
            "dir": order["dir"], "entry": entry, "lot": order["lot"], "sl_dist": order["sl_dist"],
            "sl": entry - order["dir"] * order["sl_dist"], "tp": entry + order["dir"] * order["tp_dist"],
            "record": dict(order["record"], entry_time=bar_time, entry_price=round(entry, 6)),
        }
        return True

    # ----------------------------------------------------------------- run
    def run(self, progress=None):
        offset = timedelta(hours=self.cfg.local_minus_server_hours)
        day, trades_today, day_start_equity, loss_hit = None, 0, self.balance, False

        for step, t in enumerate(self.times):
            bars = {s: self.row[s][t] for s in self.symbols if t in self.row[s]}

            # 1. fill orders decided on the previous candle
            for symbol in [s for s in self.pending if s in bars]:
                if not self._fill(symbol, self.h1[symbol].iloc[bars[symbol]], t):
                    trades_today -= 1
            for symbol in [s for s, o in self.pending.items() if t - o["decided"] > self.step]:
                self.pending.pop(symbol)
                trades_today -= 1
                self.rejections["market_closed"] += 1

            # 2. stop-loss / take-profit on this candle
            for symbol in [s for s in self.open if s in bars]:
                pos = self.open[symbol]
                hit = self._check_exit(symbol, pos, self.h1[symbol].iloc[bars[symbol]], t)
                if hit:
                    self._close(symbol, self.open.pop(symbol), hit[0], hit[1], t)

            # 3. equity at this candle's close
            equity = self.balance + sum(
                self._floating(s, p, self.h1[s].iloc[bars[s]]) for s, p in self.open.items() if s in bars)

            # 4. decisions at the candle close
            decision_time = t + self.step
            local_time = decision_time + offset
            if local_time.date() != day:
                if day is not None:
                    self.equity_curve.append({"date": day, "balance": round(self.balance, 2),
                                              "equity": round(equity, 2)})
                day, trades_today, day_start_equity, loss_hit = local_time.date(), 0, equity, False
            if self.cfg.use_filters and day_start_equity > 0 and not loss_hit:
                loss_hit = (day_start_equity - equity) / day_start_equity * 100 >= DAILY_LOSS_LIMIT_PCT
            if not is_market_open(local_time) or loss_hit:
                continue
            if (self.cfg.start is not None and decision_time < self.cfg.start) or \
                    (self.cfg.end is not None and decision_time > self.cfg.end):
                continue
            for symbol in self.symbols:
                if trades_today >= (self.cfg.max_daily_trades or MAX_DAILY_TRADES):
                    break
                i = bars.get(symbol)
                if i is None or i + 1 < BARS_TO_FETCH or symbol in self.open or symbol in self.pending:
                    continue
                self._decide(symbol, i, decision_time, local_time)
                if symbol in self.pending:
                    trades_today += 1

            if progress and step % 500 == 0:
                progress(step, len(self.times))

        # Close whatever is still open at the last price
        for symbol, pos in list(self.open.items()):
            last = self.h1[symbol].iloc[-1]
            spread = last["spread"] * self.specs[symbol].point
            price = last["close"] if pos["dir"] == 1 else last["close"] + spread
            self._close(symbol, pos, "END", price, last["time"])
        self.open.clear()
        if day is not None:
            self.equity_curve.append({"date": day, "balance": round(self.balance, 2),
                                      "equity": round(self.balance, 2)})
        return self.trades


# --------------------------------------------------------------- statistics
def summarize(trades, start_balance):
    n = len(trades)
    wins = [t for t in trades if t["pnl"] > 0]
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = -sum(t["pnl"] for t in trades if t["pnl"] <= 0)
    balance = peak = start_balance
    max_dd = max_dd_pct = 0.0
    for t in trades:
        balance += t["pnl"]
        peak = max(peak, balance)
        max_dd = max(max_dd, peak - balance)
        max_dd_pct = max(max_dd_pct, (peak - balance) / peak * 100 if peak > 0 else 0)
    net = sum(t["pnl"] for t in trades)
    return {
        "trades": n,
        "win_rate": round(100 * len(wins) / n, 1) if n else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "expectancy_r": round(sum(t["r_multiple"] for t in trades) / n, 3) if n else None,
        # average spread paid per trade, in R: expectancy_r + spread_r = result before costs
        "spread_r": round(sum(t.get("spread_sl") or 0 for t in trades) / n, 3) if n else None,
        "net": round(net, 2),
        "return_pct": round(100 * net / start_balance, 1) if start_balance else None,
        "max_drawdown": round(max_dd, 2),
        "max_drawdown_pct": round(max_dd_pct, 1),
        "tp": sum(t["outcome"] == "TP" for t in trades),
        "sl": sum(t["outcome"] == "SL" for t in trades),
    }


def breakdown(trades, key, start_balance):
    groups = {}
    for t in trades:
        groups.setdefault(t[key], []).append(t)
    rows = [dict(summarize(ts, start_balance), name=name) for name, ts in groups.items()]
    return sorted(rows, key=lambda r: r["net"], reverse=True)
