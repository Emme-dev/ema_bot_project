"""Describe a trade signal as numbers, for the learning filter.

The live bot and the backtester both call `signal_features`, so the model
sees exactly the same inputs in both. Everything is computed from closed
candles only (no look-ahead).

Directional features are multiplied by the trade direction (+1 buy, -1 sell),
so "positive" always means "in favour of the trade": e.g. ema50_slope > 0 is
a rising EMA for a buy and a falling one for a sell.
"""
import numpy as np

from trading.signal_engine import atr

ASSET_CLASS = {"XAU": "metal", "XAG": "metal", "OIL": "oil",
               "US30": "index", "US500": "index", "UK100": "index"}


def asset_class(symbol):
    for key, name in ASSET_CLASS.items():
        if key in symbol:
            return name
    return "fx_jpy" if "JPY" in symbol else "fx"


def _ema(series, span):
    return series.ewm(span=span, adjust=False).mean()


def _rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain.iloc[-1] / loss.iloc[-1] if loss.iloc[-1] > 0 else np.inf
    return 100 - 100 / (1 + rs)


def _adx(df, period=14):
    high, low, close = df["high"], df["low"], df["close"]
    up, down = high.diff(), -low.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    tr = np.maximum(high - low, np.maximum((high - close.shift()).abs(), (low - close.shift()).abs()))
    smooth = lambda s: s.ewm(alpha=1 / period, adjust=False).mean()
    atr_s = smooth(tr)
    plus_di = 100 * smooth(plus_dm) / atr_s
    minus_di = 100 * smooth(minus_dm) / atr_s
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    value = smooth(dx.fillna(0)).iloc[-1]
    return float(value), float(plus_di.iloc[-1] - minus_di.iloc[-1])


def signal_features(window, pattern, symbol, session, trend, spread, sl_dist):
    """Feature dict for one signal, or None when there is too little history.

    window: closed candles up to the signal (oldest first); pattern: the chosen
    detector output; trend: "bullish"/"bearish"/"neutral"; spread and sl_dist
    in price units.
    """
    if len(window) < 210:
        return None
    close = window["close"]
    vol = atr(window)
    if not vol:
        return None
    d = 1 if pattern["signal"] == "buy" else -1
    c = close.iloc[-1]
    bar = window.iloc[-1]
    ema20, ema50, ema200 = _ema(close, 20), _ema(close, 50), _ema(close, 200)
    adx, di_diff = _adx(window)
    tr_long = (window["high"] - window["low"]).tail(100).mean()
    high50, low50 = window["high"].tail(50).max(), window["low"].tail(50).min()
    rng = bar["high"] - bar["low"]
    trend_sign = {"bullish": 1, "bearish": -1}.get(trend, 0)

    return {
        # categorical
        "strategy": pattern["strategy"],
        "session": session,
        "asset": asset_class(symbol),
        "hour": str(int(window["time"].iloc[-1].hour)),
        # numeric
        "is_buy": float(d == 1),
        "strength": float(pattern["strength"]),
        "trend_align": float(trend_sign * d),
        "spread_sl": float(spread / sl_dist) if sl_dist else 0.0,
        "vol_regime": float(vol / tr_long) if tr_long else 1.0,
        "dist_ema20": float((c - ema20.iloc[-1]) / vol * d),
        "dist_ema50": float((c - ema50.iloc[-1]) / vol * d),
        "dist_ema200": float((c - ema200.iloc[-1]) / vol * d),
        "ema50_slope": float((ema50.iloc[-1] - ema50.iloc[-6]) / vol * d),
        "ema_stack": float(np.sign(ema50.iloc[-1] - ema200.iloc[-1]) * d),
        "rsi": float((_rsi(close) - 50) / 50 * d),
        "adx": adx / 100,
        "di_align": float(di_diff / 100 * d),
        "momentum10": float((c - close.iloc[-11]) / vol * d),
        "range_pos50": float(((c - low50) / (high50 - low50) - 0.5) * d) if high50 > low50 else 0.0,
        "body_ratio": float(abs(bar["close"] - bar["open"]) / rng) if rng > 0 else 0.0,
        "close_pos": float(((bar["close"] - bar["low"]) / rng - 0.5) * d) if rng > 0 else 0.0,
        "candle_atr": float(rng / vol),
    }


CATEGORICAL = ["strategy", "session", "asset", "hour"]
