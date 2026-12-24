from config.settings import MIN_CANDLE_SIZE

def detect_doji_reversal(df, symbol):
    """Doji reversal pattern at key levels"""
    if len(df) < 3:
        return None

    current = df.iloc[-1]
    previous = df.iloc[-2]

    body = abs(current['close'] - current['open'])
    total_range = current['high'] - current['low']

    if total_range < MIN_CANDLE_SIZE:
        return None

    if body / total_range > 0.1:
        return None  # Not a doji

    prev_body = abs(previous['close'] - previous['open'])

    if (previous['close'] > previous['open'] and prev_body > total_range * 0.5):
        return {
            "signal": "sell",
            "strategy": "doji_reversal",
            "type": "doji_bearish_reversal",
            "strength": prev_body / total_range,
            "entry_price": current['low'],
            "details": "Doji after strong bullish move"
        }

    elif (previous['close'] < previous['open'] and prev_body > total_range * 0.5):
        return {
            "signal": "buy",
            "strategy": "doji_reversal",
            "type": "doji_bullish_reversal",
            "strength": prev_body / total_range,
            "entry_price": current['high'],
            "details": "Doji after strong bearish move"
        }

    return None
