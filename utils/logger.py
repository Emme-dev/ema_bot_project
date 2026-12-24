import logging
import os
import sys
from logging.handlers import RotatingFileHandler

import requests

from config.settings import TELEGRAM_TOKEN, TELEGRAM_CHAT_ID

TELEGRAM_MAX_LEN = 4096
LOG_DIR = "logs"


def _build_logger():
    logger = logging.getLogger("trading_bot")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("[%(asctime)s] %(message)s", "%Y-%m-%d %H:%M:%S")

    # Emojis would crash a cp1252 console/redirect; replace instead of raising
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(errors="replace")
        except (ValueError, OSError):
            pass
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    logger.addHandler(console)

    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        file_handler = RotatingFileHandler(
            os.path.join(LOG_DIR, "bot.log"), maxBytes=5_000_000, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except OSError as e:
        logger.warning(f"⚠️ File logging disabled: {e}")
    return logger


_logger = _build_logger()


def send_telegram_message(text):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text[:TELEGRAM_MAX_LEN]}
    try:
        response = requests.post(url, data=payload, timeout=10)
        if response.status_code != 200:
            _logger.warning(f"❌ Telegram HTTP {response.status_code}: {response.text[:200]}")
            return False
        return True
    except requests.RequestException as e:
        # Don't log `e` verbatim: the URL inside it contains the bot token
        _logger.warning(f"❌ Telegram error: {type(e).__name__}")
        return False


def log_message(message, send_telegram=False):
    """Log to console + logs/bot.log, optionally also to Telegram."""
    _logger.info(message)
    if send_telegram:
        send_telegram_message(message)
