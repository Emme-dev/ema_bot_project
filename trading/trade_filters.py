"""Checks run just before an order is sent.

Each function returns a list of short reason strings; an empty list means
"allowed". main.py logs them as `Skipped <symbol> (<strategy>): <reasons>`.
"""
from datetime import datetime, timezone

import MetaTrader5 as mt5

from config.settings import (
    SYMBOLS, MAGIC_NUMBER, MAX_RISK_PER_TRADE_PCT,
    MAX_OPEN_POSITIONS, MAX_POSITIONS_PER_CURRENCY, NO_NEW_TRADES_SERVER,
    FRIDAY_CUTOFF_SERVER, NO_TRADE_DATES, MAX_SPREAD_TO_SL, STALE_TICK_SECONDS,
)


# ------------------------------------------------------------------ time
def server_now():
    """Trade-server clock, from the newest tick among our symbols.

    MT5 stores tick times as the server's wall-clock time in epoch seconds,
    so read them as UTC to get the time MT5 itself shows.
    """
    times = [t.time for t in (mt5.symbol_info_tick(s) for s in SYMBOLS) if t and t.time]
    if not times:
        return None
    return datetime.fromtimestamp(max(times), tz=timezone.utc).replace(tzinfo=None)


def clock_reasons(now_server):
    """Rollover hours, Friday evening and holidays, at trade-server time."""
    if now_server is None:
        return ["no_server_time"]
    reasons = []
    t = now_server.time()
    if any(start <= t <= end for start, end in NO_NEW_TRADES_SERVER):
        reasons.append("rollover_hours")
    if now_server.weekday() == 4 and t >= FRIDAY_CUTOFF_SERVER:
        reasons.append("friday_close")
    if now_server.strftime("%m-%d") in NO_TRADE_DATES:
        reasons.append("holiday")
    return reasons


def time_reasons(symbol, now_server):
    """Clock rules plus a live check that this symbol's market is open."""
    reasons = clock_reasons(now_server)
    if now_server is None:
        return reasons
    tick = mt5.symbol_info_tick(symbol)
    if not tick or (now_server - datetime.fromtimestamp(tick.time, tz=timezone.utc)
                    .replace(tzinfo=None)).total_seconds() > STALE_TICK_SECONDS:
        reasons.append("market_closed")
    return reasons


def spread_reasons(sl_distance, spread):
    """Skip when the spread eats too much of the stop-loss distance."""
    if sl_distance > 0 and spread > MAX_SPREAD_TO_SL * sl_distance:
        return [f"spread_too_wide ({spread / sl_distance:.0%} of SL)"]
    return []


# ----------------------------------------------------------- correlation
def symbol_currencies(symbol, info=None):
    """Currencies a symbol is exposed to, e.g. EURUSDm -> {EUR, USD}, XAUUSDm -> {XAU, USD}."""
    info = info or mt5.symbol_info(symbol)
    if not info:
        return set()
    return {c for c in (info.currency_base, info.currency_profit) if c}


def correlation_reasons(symbol):
    """Limit open bot positions in total and per currency."""
    bot_positions = [p for p in (mt5.positions_get() or []) if p.magic == MAGIC_NUMBER]
    reasons = []
    if len(bot_positions) >= MAX_OPEN_POSITIONS:
        reasons.append(f"max_open_positions ({len(bot_positions)})")

    exposure = {}
    for p in bot_positions:
        for c in symbol_currencies(p.symbol):
            exposure[c] = exposure.get(c, 0) + 1
    crowded = sorted(c for c in symbol_currencies(symbol)
                     if exposure.get(c, 0) >= MAX_POSITIONS_PER_CURRENCY)
    if crowded:
        reasons.append(f"currency_exposure ({', '.join(crowded)})")
    return reasons


# ------------------------------------------------------------------ risk
def trade_risk(symbol, lot, sl_distance, info=None):
    """Account-currency loss if the stop-loss is hit at this lot size."""
    info = info or mt5.symbol_info(symbol)
    if not info or not info.trade_tick_size:
        return None
    return lot * (sl_distance / info.trade_tick_size) * info.trade_tick_value


def risk_guard_reasons(risk, balance, currency, lot):
    """Too much money at risk for this balance (pure: used by the backtester too)."""
    limit = balance * MAX_RISK_PER_TRADE_PCT / 100
    if risk is None:
        return ["risk_unknown"]
    if risk > limit:
        return [f"risk_too_high ({risk:.2f} > {limit:.2f} {currency} at {lot} lot)"]
    return []


def risk_reasons(symbol, lot, sl_distance, order_type, price, account, info=None):
    """Risk guard plus a live free-margin check."""
    reasons = risk_guard_reasons(trade_risk(symbol, lot, sl_distance, info),
                                 account.balance, account.currency, lot)
    margin = mt5.order_calc_margin(order_type, symbol, lot, price)
    if margin is not None and margin > account.margin_free:
        reasons.append(f"insufficient_margin ({margin:.2f} > {account.margin_free:.2f})")
    return reasons
