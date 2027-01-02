from strategies.pin_bar import detect_pin_bar
from strategies.engulfing import detect_engulfing_pattern
from strategies.inside_bar import detect_inside_bar
from strategies.outside_bar import detect_outside_bar
from strategies.doji_reversal import detect_doji_reversal
from strategies.breakout import detect_breakout_pattern
from strategies.ema_pullback import detect_ema_pullback

from config.settings import STRATEGY_WEIGHTS, ENABLED_STRATEGIES
from utils.logger import log_message

# strategy name -> detector
DETECTORS = {
    "pin_bar": detect_pin_bar,
    "engulfing": detect_engulfing_pattern,
    "inside_bar": detect_inside_bar,
    "outside_bar": detect_outside_bar,
    "doji_reversal": detect_doji_reversal,
    "breakout": detect_breakout_pattern,
    "ema_pullback": detect_ema_pullback,
}


def analyze_price_action_patterns(df, symbol, enabled=None):
    """Run the enabled detectors and return valid signals, strongest first.

    `enabled` defaults to ENABLED_STRATEGIES (the backtester passes its own list).
    """
    patterns = []
    names = ENABLED_STRATEGIES if enabled is None else enabled

    for func in (DETECTORS[n] for n in names if n in DETECTORS):
        try:
            pattern = func(df, symbol)
            if pattern:
                # Apply weight multiplier to signal strength
                weight = STRATEGY_WEIGHTS.get(pattern["strategy"], 1.0)
                pattern["weighted_strength"] = pattern["strength"] * weight
                patterns.append(pattern)
        except Exception as e:
            log_message(f"❌ Error in {func.__name__} for {symbol}: {str(e)}")

    # Sort strongest signal first
    patterns.sort(key=lambda p: p["weighted_strength"], reverse=True)
    return patterns
