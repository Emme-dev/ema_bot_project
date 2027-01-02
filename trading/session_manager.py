from datetime import datetime, time as dt_time

from config.settings import MARKET_SESSIONS
from utils.logger import log_message

_last_reset_date = datetime.now().date()

# News blackout windows (local PC time)
BLACKOUT_PERIODS = [
    (dt_time(14, 30), dt_time(15, 30)),  # US News
    (dt_time(8, 30), dt_time(9, 30)),    # EU News
]


def is_market_open(now=None):
    """Weekday and not in a news blackout. `now` is local time (default: the clock)."""
    now = now or datetime.now()

    if now.weekday() >= 5:
        return False  # Weekend

    current_time = now.time()
    return not any(start <= current_time <= end for start, end in BLACKOUT_PERIODS)


def get_active_session(now=None):
    """Active session at local time `now` (first match wins on overlaps)."""
    t = (now or datetime.now()).time()
    for session, period in MARKET_SESSIONS.items():
        if period["start"] <= t <= period["end"]:
            return session
    return "off_hours"


def reset_daily_stats(stats: dict):
    """Clear the given stats dict once per calendar day. Safe to call often."""
    global _last_reset_date
    today = datetime.now().date()
    if today != _last_reset_date:
        stats.clear()
        _last_reset_date = today
        log_message("📊 Daily stats reset", True)
