from config.settings import SYMBOL_SETTINGS
from config.settings import MAX_BODY_RATIO
from config.settings import MIN_CANDLE_SIZE

def detect_pin_bar(df, symbol):
    """Pin bar detection - pure price action"""
    if len(df) < 2:
        return None

    current = df.iloc[-1]
    body = abs(current['close'] - current['open'])
    total_range = current['high'] - current['low']

    if total_range < MIN_CANDLE_SIZE:
        return None

    body_ratio = body / total_range if total_range > 0 else 1
    if body_ratio > MAX_BODY_RATIO:
        return None

    upper_tail = current['high'] - max(current['open'], current['close'])
    lower_tail = min(current['open'], current['close']) - current['low']
    min_tail_ratio = SYMBOL_SETTINGS[symbol]["min_tail_ratio"]

    if lower_tail > body * min_tail_ratio and upper_tail < body * 0.5:
        return {
            "signal": "buy",
            "strategy": "pin_bar",
            "type": "hammer",
            "strength": min(lower_tail / body, 5.0),
            "entry_price": current['high'],
            "details": f"Tail ratio: {lower_tail / body:.1f}"
        }

    elif upper_tail > body * min_tail_ratio and lower_tail < body * 0.5:
        return {
            "signal": "sell",
            "strategy": "pin_bar",
            "type": "shooting_star",
            "strength": min(upper_tail / body, 5.0),
            "entry_price": current['low'],
            "details": f"Tail ratio: {upper_tail / body:.1f}"
        }

    return None
