def detect_inside_bar(df, symbol):
    """Inside bar breakout pattern"""
    if len(df) < 2:
        return None

    current = df.iloc[-1]
    mother_bar = df.iloc[-2]

    if current['high'] <= mother_bar['high'] and current['low'] >= mother_bar['low']:
        mid_point = (mother_bar['high'] + mother_bar['low']) / 2

        if current['close'] > mid_point:
            return {
                "signal": "buy",
                "strategy": "inside_bar",
                "type": "inside_bar_bullish",
                "strength": 1.0,
                "entry_price": mother_bar['high'],
                "details": f"Mother bar range: {mother_bar['high'] - mother_bar['low']:.5f}"
            }
        else:
            return {
                "signal": "sell",
                "strategy": "inside_bar",
                "type": "inside_bar_bearish",
                "strength": 1.0,
                "entry_price": mother_bar['low'],
                "details": f"Mother bar range: {mother_bar['high'] - mother_bar['low']:.5f}"
            }

    return None
