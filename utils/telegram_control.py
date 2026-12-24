import os

import MetaTrader5 as mt5
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, filters

from config.settings import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, MAX_DAILY_TRADES
from trading.risk_manager import emergency_close_all_positions
from trading.order_manager import daily_stats
from trading.session_manager import get_active_session
from utils.logger import log_message

# Read this as `telegram_control.BOT_ACTIVE` (module attribute). Importing the
# name directly (`from ... import BOT_ACTIVE`) copies the value and /pause
# would never be seen — which was the original bug.
BOT_ACTIVE = True

# === Command Handlers ===

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "✅ Bot is alive and ready!\n"
        "/status /positions /pause /resume /reset /close_all /shutdown"
    )


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    acct = mt5.account_info()
    if acct is None:
        await update.message.reply_text(f"❌ MT5 not reachable: {mt5.last_error()}")
        return
    msg = (
        f"📊 STATUS ({'ACTIVE' if BOT_ACTIVE else 'PAUSED'})\n"
        f"Balance: ${acct.balance:.2f}\nEquity: ${acct.equity:.2f}\n"
        f"P&L: ${acct.equity - acct.balance:.2f}\n"
        f"Trades Today: {daily_stats['trades_today']}/{MAX_DAILY_TRADES}\n"
        f"Session: {get_active_session().title()}"
    )
    await update.message.reply_text(msg)


async def positions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    open_positions = mt5.positions_get()
    if not open_positions:
        await update.message.reply_text("📭 No open positions.")
        return
    message = "📌 Open Positions:\n" + "\n".join(
        f"{p.symbol} {'BUY' if p.type == mt5.POSITION_TYPE_BUY else 'SELL'} | {p.volume} | "
        f"{p.price_open} → {p.price_current} | PnL: {p.profit:.2f}"
        for p in open_positions
    )
    await update.message.reply_text(message[:4096])


async def close_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
    log_message("🚨 /close_all received from Telegram")
    closed, failed = emergency_close_all_positions()
    text = f"🚨 Closed {closed} position(s)."
    if failed:
        text += f" ❌ {failed} failed, check MT5!"
    await update.message.reply_text(text)


async def shutdown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🛑 Shutting down bot...")
    log_message("🛑 Shutdown requested via Telegram", True)
    mt5.shutdown()
    os._exit(0)


async def pause(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global BOT_ACTIVE
    BOT_ACTIVE = False
    log_message("⏸️ Trading paused via Telegram")
    await update.message.reply_text("⏸️ Trading paused. Open positions are still managed by their SL/TP.")


async def resume(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global BOT_ACTIVE
    BOT_ACTIVE = True
    log_message("▶️ Trading resumed via Telegram")
    await update.message.reply_text("▶️ Trading resumed.")


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    daily_stats.clear()
    await update.message.reply_text("🔄 Daily trade counters reset to 0.")


# === Telegram Bot Starter ===

def start_telegram_bot():
    """Run Telegram polling (blocks). Returns True on a normal stop, False if it failed."""
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        log_message("⚠️ TELEGRAM_TOKEN / TELEGRAM_CHAT_ID missing in .env: remote control disabled")
        return False
    try:
        owner_only = filters.Chat(chat_id=int(TELEGRAM_CHAT_ID))
    except ValueError:
        log_message("❌ TELEGRAM_CHAT_ID must be a numeric chat id: remote control disabled")
        return False

    app = Application.builder().token(TELEGRAM_TOKEN).build()
    handlers = {
        "start": start, "help": start, "status": status, "positions": positions,
        "close_all": close_all, "shutdown": shutdown, "pause": pause,
        "resume": resume, "reset": reset,
    }
    for name, func in handlers.items():
        # Only the configured chat may control the bot; everyone else is ignored
        app.add_handler(CommandHandler(name, func, filters=owner_only))

    try:
        log_message("📡 Telegram Bot is polling...")
        app.run_polling()
        return True
    except Exception as e:
        log_message(f"❌ Telegram startup failed (internet/DNS/token?): {type(e).__name__}: {e}")
        return False
