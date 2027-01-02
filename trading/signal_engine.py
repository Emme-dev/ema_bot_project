"""Trading decisions shared by the live bot (main.py) and the backtester.

Nothing here talks to MT5 except through `info` objects passed in, so the
backtester can replay history through exactly the same rules.
"""
from config.settings import (
    MIN_SIGNAL_STRENGTH, SYMBOL_SETTINGS, STOP_MODE, ATR_PERIOD, ATR_SL_MULT,
    REWARD_RISK,
)
from trading.symbol_utils import get_pip_size

REVERSAL_STRATEGIES = {"pin_bar", "doji_reversal"}        # trade AGAINST the H1 trend
CONTINUATION_STRATEGIES = {"engulfing", "breakout"}       # trade WITH (or neutral) H1 trend
OWN_TREND_STRATEGIES = {"ema_pullback"}                   # check the trend themselves


def trend_allows(pattern, h1_trend):
    direction = pattern["signal"]
    if pattern["strategy"] in OWN_TREND_STRATEGIES:
        return True
    if pattern["strategy"] in REVERSAL_STRATEGIES:
        return (direction == "buy" and h1_trend == "bearish") or \
               (direction == "sell" and h1_trend == "bullish")
    if pattern["strategy"] in CONTINUATION_STRATEGIES:
        return (direction == "buy" and h1_trend in ("bullish", "neutral")) or \
               (direction == "sell" and h1_trend in ("bearish", "neutral"))
    return False  # inside_bar / outside_bar have no trend rule yet


def session_allows(symbol, session):
    if any(x in symbol for x in ("GBP", "EUR")):
        return session in ("london", "new_york")
    if "JPY" in symbol:
        return session in ("tokyo", "london")
    return True


def rejection_reasons(pattern, h1_trend, symbol, session):
    reasons = []
    if not trend_allows(pattern, h1_trend):
        reasons.append("trend_mismatch")
    if not session_allows(symbol, session):
        reasons.append("session_block")
    if pattern["weighted_strength"] < MIN_SIGNAL_STRENGTH:
        reasons.append("weak_signal")
    return reasons


def choose_pattern(patterns, h1_trend, symbol, session):
    """Strongest pattern that passes every filter.

    Returns (chosen, reasons_for_best): chosen is None when nothing passes,
    and reasons_for_best explains why the strongest pattern was rejected.
    """
    for p in patterns:
        if not rejection_reasons(p, h1_trend, symbol, session):
            return p, []
    best = patterns[0]
    return None, rejection_reasons(best, h1_trend, symbol, session)


# ----------------------------------------------------------------- stops
def atr(df, period=ATR_PERIOD):
    """Average True Range of the last `period` closed bars (simple mean)."""
    if len(df) < period + 1:
        return None
    tail = df.iloc[-(period + 1):]
    high = tail["high"].to_numpy()[1:]
    low = tail["low"].to_numpy()[1:]
    prev_close = tail["close"].to_numpy()[:-1]
    true_range = [max(h - l, abs(h - pc), abs(l - pc)) for h, l, pc in zip(high, low, prev_close)]
    value = sum(true_range) / period
    return float(value) if value > 0 else None


def stop_distances(symbol, h1_df, info, mode=None, sl_mult=None, rr=None):
    """(sl_distance, tp_distance) in price units for a new trade.

    ATR mode falls back to the fixed pips when there is too little data.
    sl_mult / rr override ATR_SL_MULT / REWARD_RISK (used by the backtester).
    """
    mode = mode or STOP_MODE
    if mode == "atr":
        value = atr(h1_df)
        if value:
            sl = (sl_mult or ATR_SL_MULT) * value
            return sl, (rr or REWARD_RISK) * sl
    pip = get_pip_size(symbol, info)
    settings = SYMBOL_SETTINGS[symbol]
    return settings["sl"] * pip, settings["tp"] * pip
