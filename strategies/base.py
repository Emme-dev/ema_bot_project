from strategies.pin_bar import detect_pin_bar
from strategies.engulfing import detect_engulfing_pattern
from strategies.inside_bar import detect_inside_bar
from strategies.outside_bar import detect_outside_bar
from strategies.doji_reversal import detect_doji_reversal
from strategies.breakout import detect_breakout_pattern

from config.settings import STRATEGY_WEIGHTS
from utils.logger import log_message

def analyze_price_action_patterns(df, symbol):
    """Run all pattern detectors and return sorted list of valid signals."""
    patterns = []

    pattern_functions = [
        detect_pin_bar,
        detect_engulfing_pattern,
        detect_inside_bar,
        detect_outside_bar,
        detect_doji_reversal,
        detect_breakout_pattern
    ]

    for func in pattern_functions:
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
