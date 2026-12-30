import json
import os
from datetime import datetime

import MetaTrader5 as mt5

from config.settings import (
    MAGIC_NUMBER, DEVIATION, DAILY_LOSS_LIMIT_PCT, DRAWDOWN_WARN_PCT,
    DRAWDOWN_EMERGENCY_PCT,
)
from utils.logger import log_message
from trading.symbol_utils import get_filling_mode
from trading.trade_filters import server_now, time_reasons

# Day-start equity survives restarts here (logs/ is a persistent volume in Docker)
STATE_FILE = os.path.join("logs", "risk_state.json")

_alerts_sent = {}  # alert name -> date, so each alert goes to Telegram once per day


def _alert_once(name, message):
    """Log every time, but send to Telegram only the first time today."""
    today = datetime.now().date()
    first = _alerts_sent.get(name) != today
    _alerts_sent[name] = today
    log_message(message, first)


def emergency_close_all_positions(only_bot=False, notify=True):
    """Force-close open positions. Telegram /close_all closes everything;
    the automatic drawdown guard passes only_bot=True.

    Returns (closed, failed) counts. A position whose market is closed is
    left alone and counted as failed without sending an order.
    """
    positions = [p for p in (mt5.positions_get() or [])
                 if not only_bot or p.magic == MAGIC_NUMBER]
    if not positions:
        if notify:
            log_message("ℹ️ No positions to close")
        return 0, 0

    closed, failed = 0, []
    now = server_now()
    for pos in positions:
        try:
            tick = mt5.symbol_info_tick(pos.symbol)
            info = mt5.symbol_info(pos.symbol)
            if not tick or not info:
                failed.append(f"{pos.symbol}#{pos.ticket} (no price)")
                continue
            if info.trade_mode == mt5.SYMBOL_TRADE_MODE_DISABLED:
                failed.append(f"{pos.symbol}#{pos.ticket} (trading disabled)")
                continue
            if "market_closed" in time_reasons(pos.symbol, now):
                failed.append(f"{pos.symbol}#{pos.ticket} (market closed, will retry)")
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
    if notify:
        log_message(msg, True)
    else:
        _alert_once("emergency_result", msg)
    return closed, len(failed)


def monitor_drawdown():
    """Floating-loss guard, checked every 15 minutes.

    Each trade already has a stop-loss, so this is only a backstop: a warning
    once a day, and at DRAWDOWN_EMERGENCY_PCT it closes the bot's own
    positions. While a market is closed, closing fails; it retries quietly on
    the next check instead of alerting every time.
    """
    account_info = mt5.account_info()
    if not account_info or account_info.balance <= 0:
        return

    drawdown = (account_info.balance - account_info.equity) / account_info.balance * 100

    if drawdown >= DRAWDOWN_EMERGENCY_PCT:
        _alert_once("drawdown_emergency",
                    f"🚨 DRAWDOWN CRITICAL: {drawdown:.1f}% - closing the bot's positions")
        emergency_close_all_positions(only_bot=True, notify=False)
    elif drawdown >= DRAWDOWN_WARN_PCT:
        _alert_once("drawdown_warn", f"⚠️ DRAWDOWN WARNING: {drawdown:.1f}%")


# ------------------------------------------------------- daily loss limit
def _load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(tmp, STATE_FILE)


def daily_loss_limit_hit(account_info):
    """True once today's loss (closed + floating) reaches DAILY_LOSS_LIMIT_PCT.

    Today's starting equity is recorded at the first check of the day and
    kept in logs/risk_state.json, so a restart does not reset the limit.
    """
    today = datetime.now().date().isoformat()
    state = _load_state()
    if state.get("date") != today or state.get("login") != account_info.login:
        state = {"date": today, "login": account_info.login,
                 "start_equity": account_info.equity, "hit": False}
        _save_state(state)

    start = state["start_equity"]
    if start <= 0:
        return False
    loss_pct = (start - account_info.equity) / start * 100

    if loss_pct >= DAILY_LOSS_LIMIT_PCT and not state["hit"]:
        state["hit"] = True
        _save_state(state)
        log_message(f"🛑 Daily loss limit reached: -{loss_pct:.1f}% today "
                    f"(limit {DAILY_LOSS_LIMIT_PCT}%). No new trades until tomorrow; "
                    f"open positions keep their SL/TP.", True)
    return state["hit"]
