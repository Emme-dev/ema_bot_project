from config.settings import SYMBOL_SETTINGS
from trading.symbol_utils import get_pip_size

INDEX_SYMBOLS = ["US30", "US500", "NAS100", "GER40", "UK100"]
RANGE_BARS = 8


def _min_range_in_price(symbol):
    min_range = SYMBOL_SETTINGS[symbol]["breakout_min_range"]
    if any(x in symbol for x in INDEX_SYMBOLS):
        return min_range  # configured directly in index points
    pip = get_pip_size(symbol)
    if pip is None:  # no broker info: fall back to classic FX pip sizes
        pip = 0.01 if "JPY" in symbol else 0.0001
    return min_range * pip


def detect_breakout_pattern(df, symbol):
    """Close beyond the high/low of the preceding RANGE_BARS candles."""
    if len(df) < RANGE_BARS + 2:
        return None

    # Range must EXCLUDE the current bar, otherwise close > range_high is impossible
    range_bars = df.iloc[-(RANGE_BARS + 1):-1]
    current = df.iloc[-1]

    range_high = range_bars['high'].max()
    range_low = range_bars['low'].min()
    range_size = range_high - range_low

    if range_size <= 0 or range_size < _min_range_in_price(symbol):
        return None

    if current['close'] > range_high:
        return {
            "signal": "buy",
            "strategy": "breakout",
            "type": "bullish_breakout",
            "strength": (current['close'] - range_high) / range_size,
            "entry_price": current['close'],
            "details": f"Breakout above {range_high:.5f}, range: {range_size:.5f}"
        }

    if current['close'] < range_low:
        return {
            "signal": "sell",
            "strategy": "breakout",
            "type": "bearish_breakout",
            "strength": (range_low - current['close']) / range_size,
            "entry_price": current['close'],
            "details": f"Breakout below {range_low:.5f}, range: {range_size:.5f}"
        }

    return None
