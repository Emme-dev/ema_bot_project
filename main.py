import sys
import threading
import time
from datetime import datetime, timedelta

import MetaTrader5 as mt5

from config.settings import (
    SYMBOLS, MAX_DAILY_TRADES, SIGNAL_TIMEFRAME, FRESH_SIGNAL_MINUTES,
    MT5_PATH, MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, MT5_INIT_RETRIES,
)
from data.market_data_handler import get_multi_timeframe_data, analyze_multi_timeframe_trend
from strategies.base import analyze_price_action_patterns
from trading.order_manager import (
    manage_existing_positions, place_pattern_order, daily_stats, check_daily_trade_limit,
)
from trading.risk_manager import daily_loss_limit_hit
from trading.signal_engine import choose_pattern
from trading.session_manager import is_market_open, get_active_session, reset_daily_stats
from trading.trade_filters import server_now, time_reasons, correlation_reasons
from utils import telegram_control  # read telegram_control.BOT_ACTIVE live
from utils.logger import log_message
from utils.schedule_runner import run_forever

# symbol -> time of the candle we last traded (prevents re-trading the same signal)
_last_signal_bar = {}
TIMEFRAME_LENGTH = {"H1": timedelta(hours=1), "H4": timedelta(hours=4)}[SIGNAL_TIMEFRAME]


def run_trading_session():
    reset_daily_stats(daily_stats)  # catches a missed 00:01 job (e.g. PC was asleep)

    if not telegram_control.BOT_ACTIVE:
        log_message("⏸️ Bot paused via Telegram")
        return

    if not is_market_open():
        log_message("🔒 Market closed - bot standby")
        return

    log_message(f"🤖 Running Bot - {datetime.now().strftime('%H:%M:%S')}")

    manage_existing_positions()
    account_info = mt5.account_info()
    if account_info is None:
        log_message(f"❌ MT5 disconnected: {mt5.last_error()}", True)
        return
    if daily_loss_limit_hit(account_info):
        log_message("🛑 Daily loss limit reached - no new trades today")
        return
    session = get_active_session()
    now_server = server_now()

    trades_executed = 0
    signals_found = 0

    for symbol in SYMBOLS:
        if check_daily_trade_limit():
            log_message("📊 Daily trade cap reached")
            break
        try:
            if mt5.positions_get(symbol=symbol):
                continue

            log_message(f"🔍 Checking {symbol}")
            data = get_multi_timeframe_data(symbol)
            if not data:
                continue

            candles = data[SIGNAL_TIMEFRAME]
            bar_time = candles["time"].iloc[-1]
            if _last_signal_bar.get(symbol) == bar_time:
                continue  # already traded this closed candle
            if now_server is not None and \
                    now_server - (bar_time + TIMEFRAME_LENGTH) > timedelta(minutes=FRESH_SIGNAL_MINUTES):
                continue  # this candle closed a while ago; wait for the next one

            trend = analyze_multi_timeframe_trend(data).get(SIGNAL_TIMEFRAME, "neutral")

            patterns = analyze_price_action_patterns(candles, symbol)
            if not patterns:
                continue
            signals_found += 1

            # Take the strongest pattern that passes all filters, not only patterns[0]
            chosen, reasons = choose_pattern(patterns, trend, symbol, session)
            if chosen is None:
                log_message(f"⚠️ Skipped {symbol} ({patterns[0]['strategy']}): {', '.join(reasons)}")
                continue

            # When / how much: time of day, closed market, open-position limits
            blocked = time_reasons(symbol, now_server) + correlation_reasons(symbol)
            if blocked:
                log_message(f"⚠️ Skipped {symbol} ({chosen['strategy']}): {', '.join(blocked)}")
                continue

            if place_pattern_order(symbol, chosen, mt5.account_info() or account_info, candles,
                                   session=session, trend=trend):
                trades_executed += 1
                _last_signal_bar[symbol] = bar_time

        except Exception as e:
            log_message(f"❌ Error on {symbol}: {e}")

    if signals_found:
        summary = (
            f"📊 SCAN COMPLETE\n"
            f"Signals: {signals_found}\n"
            f"Trades: {trades_executed}\n"
            f"Session: {session.title()}\n"
            f"Daily: {daily_stats['trades_today']}/{MAX_DAILY_TRADES}"
        )
        log_message(summary, trades_executed > 0)


def scheduled_statistics():
    try:
        account_info = mt5.account_info()
        if account_info is None:
            log_message(f"❌ Stats: MT5 disconnected: {mt5.last_error()}", True)
            return
        positions = mt5.positions_get()
        equity = account_info.equity
        balance = account_info.balance

        msg = f"""
📈 DAILY STATS ({datetime.now().strftime('%Y-%m-%d %H:%M')})
━━━━━━━━━━━━━━━━━━━━━━━━
💰 Balance: ${balance:.2f}
📉 Equity: ${equity:.2f}
📊 P&L: ${equity - balance:.2f}
📍 Trades Today: {daily_stats['trades_today']}/{MAX_DAILY_TRADES}
📍 Active Positions: {len(positions) if positions else 0}
📍 Session: {get_active_session().title()}
🟢 Status: {"PAUSED" if not telegram_control.BOT_ACTIVE else "ACTIVE" if is_market_open() else "STANDBY"}
━━━━━━━━━━━━━━━━━━━━━━━━
"""
        log_message(msg.strip(), True)
    except Exception as e:
        log_message(f"❌ Stats Error: {e}")


def prepare_symbols():
    """Make sure every configured symbol is in Market Watch, else data calls return None."""
    for symbol in SYMBOLS:
        if not mt5.symbol_select(symbol, True):
            log_message(f"⚠️ Symbol {symbol} not available on this broker: {mt5.last_error()}", True)


def connect_mt5():
    """Initialize MT5, retrying because the terminal can take a while to start (esp. under Wine)."""
    kwargs = {}
    if MT5_PATH:
        kwargs["path"] = MT5_PATH  # lets MT5 launch the terminal itself if it isn't running
    if MT5_LOGIN and MT5_PASSWORD and MT5_SERVER:
        kwargs.update(login=int(MT5_LOGIN), password=MT5_PASSWORD, server=MT5_SERVER)

    for attempt in range(1, MT5_INIT_RETRIES + 1):
        if mt5.initialize(**kwargs):
            return True
        error = mt5.last_error()
        log_message(f"⏳ MT5 init attempt {attempt}/{MT5_INIT_RETRIES} failed: {error}")
        if attempt == 1 and error[0] == -10005:
            log_message("ℹ️ IPC timeout usually means the terminal is not logged in to an account "
                        "or a dialog is open. In Docker: open http://localhost:6080/vnc.html, "
                        "log in (File > Login to Trade Account) and close any dialogs, "
                        "or set MT5_LOGIN / MT5_PASSWORD / MT5_SERVER in .env.")
        mt5.shutdown()
        if attempt < MT5_INIT_RETRIES:
            time.sleep(15)
    connect_mt5.last_error = error
    return False


def main():
    log_message("🚀 Starting Multi-Strategy Bot", True)

    if not connect_mt5():
        log_message("❌ MT5 INIT FAILED: " + str(getattr(connect_mt5, "last_error", "")), True)
        sys.exit(1)

    acct = mt5.account_info()
    if acct is None:
        log_message("❌ MT5 started but no account is logged in: " + str(mt5.last_error()), True)
        mt5.shutdown()
        sys.exit(1)
    log_message(f"✅ Connected to MT5 | Login: {acct.login}, Balance: ${acct.balance:.2f}", True)
    prepare_symbols()

    stop_event = threading.Event()
    scheduler = threading.Thread(
        target=run_forever, args=(run_trading_session, scheduled_statistics, stop_event),
        daemon=True, name="scheduler",
    )
    scheduler.start()

    try:
        # Blocks while polling; Ctrl+C stops it and returns True
        if not telegram_control.start_telegram_bot():
            log_message("ℹ️ Running without Telegram control. Press Ctrl+C to stop.")
            while scheduler.is_alive():
                scheduler.join(timeout=1)  # idle wait, no CPU spin
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        scheduler.join(timeout=5)
        mt5.shutdown()
        log_message("✅ Bot shutdown complete", True)


if __name__ == "__main__":
    main()
