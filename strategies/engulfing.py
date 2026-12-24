from config.settings import ENGULFING_MIN_BODY_RATIO
from config.settings import MIN_CANDLE_SIZE

def detect_engulfing_pattern(df, symbol):
    """Engulfing pattern detection"""
    if len(df) < 2:
        return None

    current = df.iloc[-1]
    previous = df.iloc[-2]

    current_body = abs(current['close'] - current['open'])
    previous_body = abs(previous['close'] - previous['open'])
    current_range = current['high'] - current['low']

    if current_range < MIN_CANDLE_SIZE:
        return None

    if current_body / current_range < ENGULFING_MIN_BODY_RATIO:
        return None

    # Bullish Engulfing
    if (previous['close'] < previous['open'] and
        current['close'] > current['open'] and
        current['open'] < previous['close'] and
        current['close'] > previous['open']):
        return {
            "signal": "buy",
            "strategy": "engulfing",
            "type": "bullish_engulfing",
            "strength": current_body / previous_body,
            "entry_price": current['close'],
            "details": f"Engulfing ratio: {current_body / previous_body:.1f}"
        }

    # Bearish Engulfing
    elif (previous['close'] > previous['open'] and
          current['close'] < current['open'] and
          current['open'] > previous['close'] and
          current['close'] < previous['open']):
        return {
            "signal": "sell",
            "strategy": "engulfing",
            "type": "bearish_engulfing",
            "strength": current_body / previous_body,
            "entry_price": current['close'],
            "details": f"Engulfing ratio: {current_body / previous_body:.1f}"
        }

    return None
