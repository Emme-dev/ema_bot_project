"""Quick check that the Telegram token in .env works. Run: python telegram_test.py"""
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from config.settings import TELEGRAM_TOKEN  # loaded from .env, never hard-code it


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print(f"📥 /start received from chat id {update.effective_chat.id}")
    await update.message.reply_text(
        f"✅ Bot is alive! Your chat id is {update.effective_chat.id}. Put it in .env as TELEGRAM_CHAT_ID."
    )


if __name__ == "__main__":
    if not TELEGRAM_TOKEN:
        raise SystemExit("TELEGRAM_TOKEN is missing from .env")
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))

    print("📡 Bot is polling... (Ctrl+C to stop)")
    app.run_polling()
