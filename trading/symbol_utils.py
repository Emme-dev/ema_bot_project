"""Broker-aware helpers for converting pips, lots and fill modes.

All pip maths in the bot goes through here so the order manager, the
position sizer, the trailing stop and the strategies agree on units.
"""
import math

import MetaTrader5 as mt5


def get_pip_size(symbol, info=None):
    """Price distance of one pip.

    Brokers quoting with fractional pips (5-digit FX, 3-digit JPY, and the
    "m" symbols this bot trades) use point * 10. This fixes the old JPY
    special case, which multiplied by 100 and made a "10 pip" stop 100 pips.
    """
    info = info or mt5.symbol_info(symbol)
    if not info:
        return None
    return info.point * 10


def get_pip_value(symbol, info=None):
    """Account-currency value of a one-pip move for 1.0 lot."""
    info = info or mt5.symbol_info(symbol)
    if not info or not info.trade_tick_size:
        return None
    return info.trade_tick_value * (get_pip_size(symbol, info) / info.trade_tick_size)


def normalize_volume(volume, info, max_volume=None):
    """Clamp a lot size to the broker's limits and round DOWN to volume_step.

    Without this, a computed lot such as 0.0734 is rejected as "Invalid volume".
    """
    upper = info.volume_max if max_volume is None else min(info.volume_max, max_volume)
    volume = max(info.volume_min, min(volume, upper))
    step = info.volume_step or 0.01
    volume = math.floor(volume / step + 1e-9) * step
    decimals = max(0, -int(math.floor(math.log10(step)))) if step < 1 else 0
    return round(max(volume, info.volume_min), decimals)


def get_filling_mode(info):
    """Pick a fill policy the symbol supports (IOC preferred, then FOK, then RETURN)."""
    allowed = getattr(info, "filling_mode", 0) or 0
    if allowed & 2:  # SYMBOL_FILLING_IOC
        return mt5.ORDER_FILLING_IOC
    if allowed & 1:  # SYMBOL_FILLING_FOK
        return mt5.ORDER_FILLING_FOK
    return mt5.ORDER_FILLING_RETURN
