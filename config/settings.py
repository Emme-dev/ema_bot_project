import os
from datetime import time as dt_time

import MetaTrader5 as mt5
from dotenv import load_dotenv

load_dotenv()

# === SYMBOL SETTINGS ===
SYMBOL_SETTINGS = {
    "EURUSDm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 15},
    "GBPUSDm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 20},
    "USDJPYm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 15},
    "AUDUSDm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 15},
    "USDCADm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 15},
    "NZDUSDm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 15},
    "USDCHFm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 15},
    "EURGBPm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 15},
    "EURJPYm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 20},
    "GBPJPYm": {"sl": 10, "tp": 20, "min_tail_ratio": 2.0, "breakout_min_range": 25},
    "US30m": {"sl": 50, "tp": 100, "min_tail_ratio": 2.5, "breakout_min_range": 200},
    "US500m": {"sl": 100, "tp": 200, "min_tail_ratio": 2.5, "breakout_min_range": 80},
    # "NAS100m": {"sl": 100, "tp": 200, "min_tail_ratio": 2.5, "breakout_min_range": 50},
    # "GER40m": {"sl": 150, "tp": 300, "min_tail_ratio": 2.5, "breakout_min_range": 50},
    "UK100m": {"sl": 100, "tp": 200, "min_tail_ratio": 2.5, "breakout_min_range": 80},
    # "BTCUSDm": {"sl": 50, "tp": 200, "min_tail_ratio": 3.0, "breakout_min_range": 30},
    # "ETHUSDm": {"sl": 200, "tp": 400, "min_tail_ratio": 3.0, "breakout_min_range": 150},
    "XAUUSDm": {"sl": 100, "tp": 200, "min_tail_ratio": 2.5, "breakout_min_range": 50},
    "XAGUSDm": {"sl": 50, "tp": 100, "min_tail_ratio": 2.5, "breakout_min_range": 20},
    "USOILm": {"sl": 50, "tp": 100, "min_tail_ratio": 2.5, "breakout_min_range": 20},
}

SYMBOLS = list(SYMBOL_SETTINGS.keys())

# === TIMEFRAMES ===
TIMEFRAMES = {
    "M15": mt5.TIMEFRAME_M15,
    "H1": mt5.TIMEFRAME_H1,
    "H4": mt5.TIMEFRAME_H4
}

# === TRADING PARAMETERS ===
LOT = 0.01                  # fallback lot when risk sizing is impossible
MAX_LOT = 0.1               # hard cap per trade
RISK_PERCENT = 1.0          # % of balance risked per trade (x strategy weight, max 2x)
MAX_DAILY_TRADES = 8
MAX_POSITIONS_PER_SYMBOL = 1
MIN_SIGNAL_STRENGTH = 1.0   # weighted strength needed to trade
MAGIC_NUMBER = 123456       # identifies this bot's orders
DEVIATION = 20              # max slippage in points
TRAIL_TRIGGER_PROFIT = 50   # account-currency profit before trailing the SL
BARS_TO_FETCH = 50

# === RISK GUARD ===
# If even the broker's smallest lot would risk more than this % of the balance
# (e.g. silver on a small account), the trade is skipped instead of oversized.
MAX_RISK_PER_TRADE_PCT = 6.0

# === DAILY LOSS LIMIT / DRAWDOWN ===
# Stop opening new trades for the rest of the day once the account is down
# this % from the day's starting equity (open positions keep their SL/TP).
DAILY_LOSS_LIMIT_PCT = 5.0
DRAWDOWN_WARN_PCT = 5.0        # one Telegram warning per day on floating loss
DRAWDOWN_EMERGENCY_PCT = 20.0  # last resort: close the bot's own positions

# === CORRELATION LIMIT ===
MAX_OPEN_POSITIONS = 2             # bot positions open at the same time
MAX_POSITIONS_PER_CURRENCY = 1     # e.g. only one open trade involving USD

# === TIME / SPREAD FILTERS (trade-server time, the time MT5 shows) ===
NO_NEW_TRADES_SERVER = [           # daily rollover: wide spreads
    (dt_time(23, 0), dt_time(23, 59, 59)),
    (dt_time(0, 0), dt_time(1, 0)),
]
FRIDAY_CUTOFF_SERVER = dt_time(20, 0)  # no new trades into the weekend gap
NO_TRADE_DATES = ["12-24", "12-25", "12-31", "01-01"]  # MM-DD: holidays / early closes
MAX_SPREAD_TO_SL = 0.20            # skip if spread > 20% of the stop-loss distance
STALE_TICK_SECONDS = 600           # no price for 10 min = that market is closed

# === STRATEGY WEIGHTS ===
STRATEGY_WEIGHTS = {
    "pin_bar": 1.0,
    "engulfing": 1.2,
    "inside_bar": 0.8,
    "outside_bar": 1.1,
    "doji_reversal": 0.9,
    "breakout": 1.3
}

# === CANDLE FILTER SETTINGS ===
MIN_CANDLE_SIZE = 0.0005
MAX_BODY_RATIO = 0.3
ENGULFING_MIN_BODY_RATIO = 0.5


# === SESSIONS ===
MARKET_SESSIONS = {
    "london": {"start": dt_time(8, 0), "end": dt_time(17, 0)},
    "new_york": {"start": dt_time(13, 0), "end": dt_time(22, 0)},
    "tokyo": {"start": dt_time(0, 0), "end": dt_time(9, 0)},
}

# NOTE: these times are compared against the PC's LOCAL clock (datetime.now()).

# === MT5 CONNECTION (all optional, from .env) ===
# Leave empty to attach to whatever terminal/account is already open (normal Windows use).
MT5_PATH = os.getenv("MT5_PATH", "")          # e.g. C:\Program Files\MetaTrader 5\terminal64.exe
MT5_LOGIN = os.getenv("MT5_LOGIN", "")
MT5_PASSWORD = os.getenv("MT5_PASSWORD", "")
MT5_SERVER = os.getenv("MT5_SERVER", "")
MT5_INIT_RETRIES = int(os.getenv("MT5_INIT_RETRIES", "5"))

# === TELEGRAM CONFIG (from .env, never hard-code) ===
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
