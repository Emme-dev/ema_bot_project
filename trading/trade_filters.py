"""Checks run just before an order is sent.

Each function returns a list of short reason strings; an empty list means
"allowed". main.py logs them as `Skipped <symbol> (<strategy>): <reasons>`.
"""
from datetime import datetime, timezone

import MetaTrader5 as mt5

from config.settings import (
    SYMBOLS, SYMBOL_SETTINGS, MAGIC_NUMBER, MAX_RISK_PER_TRADE_PCT,
    MAX_OPEN_POSITIONS, MAX_POSITIONS_PER_CURRENCY, NO_NEW_TRADES_SERVER,
    FRIDAY_CUTOFF_SERVER, NO_TRADE_DATES, MAX_SPREAD_TO_SL, STALE_TICK_SECONDS,
)
from trading.symbol_utils import get_pip_size, get_pip_value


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


def time_reasons(symbol, now_server):
    """Rollover hours, Friday evening, holidays and closed markets."""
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

    tick = mt5.symbol_info_tick(symbol)
    if not tick or (now_server - datetime.fromtimestamp(tick.time, tz=timezone.utc)
                    .replace(tzinfo=None)).total_seconds() > STALE_TICK_SECONDS:
        reasons.append("market_closed")
    return reasons


def spread_reasons(symbol, info=None, tick=None):
    info = info or mt5.symbol_info(symbol)
    tick = tick or mt5.symbol_info_tick(symbol)
    if not info or not tick:
        return ["no_price"]
    sl_distance = SYMBOL_SETTINGS[symbol]["sl"] * get_pip_size(symbol, info)
    spread = tick.ask - tick.bid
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
def trade_risk(symbol, lot, info=None):
    """Account-currency loss if the stop-loss is hit at this lot size."""
    info = info or mt5.symbol_info(symbol)
    pip_value = get_pip_value(symbol, info) if info else None
    if not pip_value:
        return None
    return lot * SYMBOL_SETTINGS[symbol]["sl"] * pip_value


def risk_reasons(symbol, lot, order_type, price, account, info=None):
    """Too much money at risk for this account, or not enough free margin."""
    reasons = []
    risk = trade_risk(symbol, lot, info)
    limit = account.balance * MAX_RISK_PER_TRADE_PCT / 100
    if risk is None:
        reasons.append("risk_unknown")
    elif risk > limit:
        reasons.append(f"risk_too_high ({risk:.2f} > {limit:.2f} {account.currency} "
                       f"at {lot} lot)")

    margin = mt5.order_calc_margin(order_type, symbol, lot, price)
    if margin is not None and margin > account.margin_free:
        reasons.append(f"insufficient_margin ({margin:.2f} > {account.margin_free:.2f})")
    return reasons
