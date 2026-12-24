import MetaTrader5 as mt5

from config.settings import MAGIC_NUMBER, DEVIATION
from utils.logger import log_message
from trading.symbol_utils import get_filling_mode


def emergency_close_all_positions():
    """Force-close ALL open positions on the account (bot and manual).

    Returns (closed, failed) counts.
    """
    positions = mt5.positions_get()
    if not positions:
        log_message("ℹ️ No positions to close")
        return 0, 0

    closed, failed = 0, []
    for pos in positions:
        try:
            tick = mt5.symbol_info_tick(pos.symbol)
            info = mt5.symbol_info(pos.symbol)
            if not tick or not info:
                failed.append(f"{pos.symbol}#{pos.ticket} (no price)")
                continue

            is_buy = pos.type == mt5.POSITION_TYPE_BUY
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": pos.symbol,
                "volume": pos.volume,
                "type": mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY,
                "position": pos.ticket,
                "price": tick.bid if is_buy else tick.ask,
                "deviation": DEVIATION,
                "magic": MAGIC_NUMBER,
                "comment": "EMERGENCY_CLOSE",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": get_filling_mode(info),
            }

            result = mt5.order_send(request)
            if result is not None and result.retcode == mt5.TRADE_RETCODE_DONE:
                closed += 1
            else:
                reason = result.comment if result is not None else mt5.last_error()
                failed.append(f"{pos.symbol}#{pos.ticket} ({reason})")
        except Exception as e:
            failed.append(f"{pos.symbol}#{pos.ticket} ({e})")

    msg = f"🚨 Emergency: Closed {closed}/{len(positions)} positions"
    if failed:
        msg += "\n❌ FAILED: " + ", ".join(failed)
    log_message(msg, True)
    return closed, len(failed)


def monitor_drawdown(threshold_warn=5, threshold_emergency=10):
    """Check account drawdown and respond accordingly."""
    account_info = mt5.account_info()
    if not account_info or account_info.balance <= 0:
        return

    drawdown = (account_info.balance - account_info.equity) / account_info.balance * 100

    if drawdown > threshold_emergency:
        log_message(f"🚨 DRAWDOWN CRITICAL: {drawdown:.1f}% - CLOSING ALL", True)
        emergency_close_all_positions()
    elif drawdown > threshold_warn:
        log_message(f"⚠️ DRAWDOWN WARNING: {drawdown:.1f}%", True)
