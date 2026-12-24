import MetaTrader5 as mt5
import pandas as pd

from utils.logger import log_message
from config.settings import TIMEFRAMES, BARS_TO_FETCH


def get_multi_timeframe_data(symbol, bars=BARS_TO_FETCH):
    """Get CLOSED candles for each timeframe.

    start_pos=1 skips the still-forming bar, so patterns don't "repaint"
    (a pin bar at 10:15 can be a full-bodied candle by 11:00).
    """
    data = {}
    for tf_name, tf_value in TIMEFRAMES.items():
        rates = mt5.copy_rates_from_pos(symbol, tf_value, 1, bars)
        if rates is None or len(rates) == 0:
            log_message(f"⚠️ No data for {symbol} {tf_name}: {mt5.last_error()}")
            return None
        df = pd.DataFrame(rates)
        df['time'] = pd.to_datetime(df['time'], unit='s')
        data[tf_name] = df
    return data


def get_trend_direction(df):
    """Determine trend direction using simple price action (higher highs/lows)."""
    if len(df) < 20:
        return "neutral"

    highs = df['high'].tail(20)
    lows = df['low'].tail(20)

    if highs.iloc[-1] > highs.iloc[-10] and lows.iloc[-1] > lows.iloc[-10]:
        return "bullish"
    if highs.iloc[-1] < highs.iloc[-10] and lows.iloc[-1] < lows.iloc[-10]:
        return "bearish"
    return "neutral"


def analyze_multi_timeframe_trend(data):
    """Analyze trend across multiple timeframes"""
    return {
        tf: "neutral" if df is None or df.empty else get_trend_direction(df)
        for tf, df in data.items()
    }
