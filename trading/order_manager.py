import MetaTrader5 as mt5
from datetime import datetime
from collections import defaultdict

from config.settings import (
    SYMBOL_SETTINGS, LOT, RISK_PERCENT, MAX_DAILY_TRADES, MAX_LOT,
    MAGIC_NUMBER, DEVIATION, TRAIL_TRIGGER_PROFIT,
)
from utils.logger import log_message
from trading.session_manager import get_active_session
from trading.symbol_utils import get_pip_size, get_pip_value, normalize_volume, get_filling_mode
from trading.trade_filters import spread_reasons, risk_reasons, trade_risk

# Global trackers
daily_stats = defaultdict(int)
trade_log = []


def _result_ok(result):
    return result is not None and result.retcode == mt5.TRADE_RETCODE_DONE


def _result_error(result):
    if result is None:
        return f"no response ({mt5.last_error()})"
    return f"{result.retcode} {result.comment}"


def calculate_position_size(symbol, account_balance, strategy_weight=1.0, info=None):
    """Risk-based lot size: risk RISK_PERCENT * weight of balance over the SL distance."""
    info = info or mt5.symbol_info(symbol)
    if not info:
        return LOT

    risk_amount = account_balance * (RISK_PERCENT / 100) * strategy_weight
    pip_value = get_pip_value(symbol, info)
    sl_pips = SYMBOL_SETTINGS[symbol]["sl"]

    if not pip_value or sl_pips <= 0:
        return normalize_volume(LOT, info, MAX_LOT)
    return normalize_volume(risk_amount / (sl_pips * pip_value), info, MAX_LOT)


def modify_position(ticket, symbol, sl, tp):
    """Modify SL/TP for an existing position."""
    request = {
        "action": mt5.TRADE_ACTION_SLTP,
        "position": ticket,
        "symbol": symbol,
        "sl": sl,
        "tp": tp,
    }
    result = mt5.order_send(request)
    if _result_ok(result):
        log_message(f"✅ Modified Position {ticket} | SL: {sl:.5f}")
        return True
    log_message(f"❌ Failed to modify {ticket}: {_result_error(result)}")
    return False


def manage_existing_positions():
    """Trail the stop on this bot's profitable positions."""
    positions = mt5.positions_get()
    if not positions:
        return

    for pos in positions:
        if pos.magic != MAGIC_NUMBER:
            continue  # never touch manual trades or other EAs
        try:
            symbol = pos.symbol
            if symbol not in SYMBOL_SETTINGS or pos.profit <= TRAIL_TRIGGER_PROFIT:
                continue

            info = mt5.symbol_info(symbol)
            tick = mt5.symbol_info_tick(symbol)
            if not info or not tick:
                continue

            # Trail at half the configured SL distance (in pips, not points)
            offset = SYMBOL_SETTINGS[symbol]["sl"] * 0.5 * get_pip_size(symbol, info)

            if pos.type == mt5.POSITION_TYPE_BUY:
                new_sl = round(tick.bid - offset, info.digits)
                if pos.sl == 0 or new_sl > pos.sl:
                    modify_position(pos.ticket, symbol, new_sl, pos.tp)
            else:
                new_sl = round(tick.ask + offset, info.digits)
                if pos.sl == 0 or new_sl < pos.sl:
                    modify_position(pos.ticket, symbol, new_sl, pos.tp)
        except Exception as e:
            log_message(f"❌ Error managing {pos.ticket}: {e}")


def check_daily_trade_limit():
    return daily_stats['trades_today'] >= MAX_DAILY_TRADES


def place_pattern_order(symbol, pattern, account):
    """Send a market order based on pattern data. Returns True if filled.

    `account` is mt5.account_info(). The spread and risk checks run here
    because they need the final price and lot size.
    """
    if check_daily_trade_limit():
        log_message("⚠️ Trade limit reached")
        return False

    tick = mt5.symbol_info_tick(symbol)
    info = mt5.symbol_info(symbol)
    if not tick or not info:
        log_message(f"❌ Missing symbol info for {symbol}")
        return False

    direction = pattern["signal"]
    strategy = pattern["strategy"]
    weight = min(pattern["weighted_strength"], 2.0)
    lot = calculate_position_size(symbol, account.balance, weight, info)
    pip = get_pip_size(symbol, info)
    settings = SYMBOL_SETTINGS[symbol]

    if direction == "buy":
        price = tick.ask
        sl = price - settings["sl"] * pip
        tp = price + settings["tp"] * pip
        order_type = mt5.ORDER_TYPE_BUY
    else:
        price = tick.bid
        sl = price + settings["sl"] * pip
        tp = price - settings["tp"] * pip
        order_type = mt5.ORDER_TYPE_SELL

    sl, tp = round(sl, info.digits), round(tp, info.digits)

    reasons = (spread_reasons(symbol, info, tick)
               + risk_reasons(symbol, lot, order_type, price, account, info))
    if reasons:
        log_message(f"⚠️ Skipped {symbol} ({strategy}): {', '.join(reasons)}")
        return False

    request = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": lot,
        "type": order_type,
        "price": price,
        "sl": sl,
        "tp": tp,
        "deviation": DEVIATION,
        "magic": MAGIC_NUMBER,
        # The MT5 Python API rejects longer comments with (-2, 'Invalid "comment"
        # argument'), well below the documented 31 chars. The pattern type
        # already names the strategy, e.g. "doji_bearish_reversal".
        "comment": pattern['type'][:24],
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": get_filling_mode(info),
    }

    result = mt5.order_send(request)
    if not _result_ok(result):
        log_message(f"❌ TRADE FAILED [{symbol}]: {_result_error(result)}", True)
        return False

    daily_stats['trades_today'] += 1
    daily_stats[f"{strategy}_trades"] += 1
    trade_log.append({
        "time": datetime.now(),
        "symbol": symbol,
        "strategy": strategy,
        "direction": direction,
        "price": result.price or price,
        "lot_size": lot,
        "sl": sl,
        "tp": tp,
    })
    msg = (f"✅ {direction.upper()} TRADE EXECUTED: {symbol}\n"
           f"Symbol: {symbol} | Strategy: {strategy}\n"
           f"Pattern: {pattern['type']}\n"
           f"Price: {price:.5f} | SL: {sl:.5f} | TP: {tp:.5f}\n"
           f"Lot: {lot:.2f} | Risk: {trade_risk(symbol, lot, info) or 0:.2f} {account.currency}"
           f" | Strength: {pattern['weighted_strength']:.2f}\n"
           f"Session: {get_active_session().title()}\n"
           f"Details: {pattern['details']}")
    log_message(msg, True)
    return True
