"""EMA trend pullback.

Buy when:
  1. Trend up: EMA 50 above EMA 200, close above EMA 200, EMA 50 rising.
  2. Pullback: within the last few candles price dipped to the EMA 20,
     without falling more than half an ATR below the EMA 50.
  3. Trigger: the last closed candle is bullish, closes back above the
     EMA 20 in the upper half of its range, and is not stretched more than
     EMA_MAX_EXTENSION_ATR from it.
Sell is the mirror image.

It checks the trend itself, so the bot's simpler higher-highs trend rule
does not apply to it (see trading/signal_engine.py).
"""
from config.settings import (
    EMA_FAST, EMA_MID, EMA_SLOW, EMA_PULLBACK_LOOKBACK, EMA_MAX_EXTENSION_ATR, ATR_PERIOD,
)
from trading.signal_engine import atr


def _ema(series, span):
    return series.ewm(span=span, adjust=False).mean()


def detect_ema_pullback(df, symbol):
    if len(df) < EMA_SLOW + 10:
        return None
    close = df["close"]
    fast, mid, slow = _ema(close, EMA_FAST), _ema(close, EMA_MID), _ema(close, EMA_SLOW)
    volatility = atr(df, ATR_PERIOD)
    if not volatility:
        return None

    bar = df.iloc[-1]
    f, m, s = fast.iloc[-1], mid.iloc[-1], slow.iloc[-1]
    m_before = mid.iloc[-6]
    recent = df.iloc[-EMA_PULLBACK_LOOKBACK:]
    candle_range = bar["high"] - bar["low"]
    if candle_range <= 0:
        return None
    position_in_range = (bar["close"] - bar["low"]) / candle_range
    separation = abs(m - s) / volatility          # how established the trend is

    if (m > s and bar["close"] > s and m > m_before                       # 1. uptrend
            and recent["low"].min() <= f                                  # 2. touched EMA 20
            and recent["low"].min() >= m - 0.5 * volatility               #    not deep below EMA 50
            and bar["close"] > bar["open"] and bar["close"] > f           # 3. bullish close above EMA 20
            and position_in_range >= 0.5
            and bar["close"] - f <= EMA_MAX_EXTENSION_ATR * volatility):
        return {
            "signal": "buy",
            "strategy": "ema_pullback",
            "type": "ema_pullback_bullish",
            "strength": 1.0 + 0.5 * min(separation, 2.0),
            "entry_price": bar["close"],
            "details": f"Pullback to EMA{EMA_FAST} in uptrend, EMA{EMA_MID}-EMA{EMA_SLOW} = {separation:.1f} ATR",
        }

    if (m < s and bar["close"] < s and m < m_before                       # 1. downtrend
            and recent["high"].max() >= f                                 # 2. touched EMA 20
            and recent["high"].max() <= m + 0.5 * volatility              #    not deep above EMA 50
            and bar["close"] < bar["open"] and bar["close"] < f           # 3. bearish close below EMA 20
            and position_in_range <= 0.5
            and f - bar["close"] <= EMA_MAX_EXTENSION_ATR * volatility):
        return {
            "signal": "sell",
            "strategy": "ema_pullback",
            "type": "ema_pullback_bearish",
            "strength": 1.0 + 0.5 * min(separation, 2.0),
            "entry_price": bar["close"],
            "details": f"Pullback to EMA{EMA_FAST} in downtrend, EMA{EMA_MID}-EMA{EMA_SLOW} = {separation:.1f} ATR",
        }
    return None
