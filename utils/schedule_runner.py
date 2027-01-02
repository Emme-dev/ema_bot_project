import time

import schedule

from ai import live as ai_live
from config.settings import AI_FILTER_MODE, AI_RETRAIN_WEEKDAY
from trading.order_manager import daily_stats
from trading.risk_manager import monitor_drawdown
from trading.session_manager import reset_daily_stats
from utils.logger import log_message


def setup_schedules(trading_job, stats_job):
    """Define all recurring tasks here."""
    schedule.every(15).minutes.do(trading_job)
    schedule.every(1).hours.do(stats_job)
    schedule.every(15).minutes.do(monitor_drawdown)
    # Reset the REAL counter used by the order manager (was a throwaway {} before)
    schedule.every().day.at("00:01").do(reset_daily_stats, daily_stats)
    # The AI filter learns from the bot's own closed trades (weekend: market closed)
    if AI_FILTER_MODE != "off":
        getattr(schedule.every(), AI_RETRAIN_WEEKDAY).at("12:00").do(ai_live.retrain)


def run_forever(trading_job, stats_job, stop_event=None):
    """Run all scheduled tasks until stop_event is set."""
    setup_schedules(trading_job, stats_job)
    log_message("🕓 Schedule started — running loop", True)
    try:
        trading_job()  # first scan immediately instead of waiting 15 minutes
    except Exception as e:
        log_message(f"❌ Initial scan error: {e}", True)

    while stop_event is None or not stop_event.is_set():
        try:
            schedule.run_pending()
        except Exception as e:
            log_message(f"❌ Scheduler Error: {e}", True)
        if stop_event is not None:
            stop_event.wait(30)
        else:
            time.sleep(30)
