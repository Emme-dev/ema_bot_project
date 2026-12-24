def detect_outside_bar(df, symbol):
    """Outside bar (mother bar) pattern"""
    if len(df) < 2:
        return None

    current = df.iloc[-1]
    previous = df.iloc[-2]

    prev_range = previous['high'] - previous['low']
    if prev_range <= 0:
        return None

    if current['high'] > previous['high'] and current['low'] < previous['low']:
        range_expansion = (current['high'] - current['low']) / (previous['high'] - previous['low'])

        if current['close'] > previous['high']:
            return {
                "signal": "buy",
                "strategy": "outside_bar",
                "type": "outside_bar_bullish",
                "strength": range_expansion,
                "entry_price": current['close'],
                "details": f"Range expansion: {(range_expansion - 1) * 100:.1f}%"
            }
        elif current['close'] < previous['low']:
            return {
                "signal": "sell",
                "strategy": "outside_bar",
                "type": "outside_bar_bearish",
                "strength": range_expansion,
                "entry_price": current['close'],
                "details": f"Range expansion: {(range_expansion - 1) * 100:.1f}%"
            }

    return None
