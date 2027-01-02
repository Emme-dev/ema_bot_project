"""The AI filter inside the live bot: score a trade, and keep a journal.

Every scored trade goes to logs/ai_journal.csv with its features, the
model's prediction and the MT5 order ticket. ai.train matches the tickets
with the closed positions, so the bot's own trades become training data.
"""
import csv
import os
from datetime import datetime

from ai.features import signal_features
from ai.model import WinModel, expected_r
from config.settings import AI_FILTER_MODE, AI_MIN_EDGE, AI_MODEL_PATH
from utils.logger import log_message

JOURNAL = os.path.join("logs", "ai_journal.csv")
_cache = {"mtime": None, "model": None}


def model():
    """The saved model, reloaded when ai.train writes a new one; None if missing."""
    try:
        mtime = os.path.getmtime(AI_MODEL_PATH)
    except OSError:
        return None
    if mtime != _cache["mtime"]:
        try:
            _cache["model"], _cache["mtime"] = WinModel.load(AI_MODEL_PATH), mtime
            log_message(f"🧠 AI model loaded ({_cache['model'].meta.get('trades', '?')} trades, "
                        f"trained {_cache['model'].meta.get('trained_at', '?')})")
        except Exception as e:
            log_message(f"❌ AI model unreadable: {e}")
            _cache["model"], _cache["mtime"] = None, mtime
    return _cache["model"]


def assess(candles, pattern, symbol, session, trend, spread, sl_dist, tp_dist):
    """Score a trade. allow is False only in "on" mode for a low predicted edge."""
    result = {"mode": AI_FILTER_MODE, "p": None, "edge": None, "allow": True, "features": None}
    if AI_FILTER_MODE == "off":
        return result
    try:
        result["features"] = signal_features(candles, pattern, symbol, session, trend, spread, sl_dist)
        m = model()
        if m is not None and result["features"]:
            p = float(m.predict([result["features"]])[0])
            result["p"], result["edge"] = p, expected_r(p, tp_dist / sl_dist)
            result["allow"] = AI_FILTER_MODE != "on" or result["edge"] >= AI_MIN_EDGE
    except Exception as e:   # the filter must never stop the bot
        log_message(f"❌ AI filter error on {symbol}: {e}")
    return result


def describe(result):
    if result["p"] is None:
        return "AI: no model yet" if result["mode"] != "off" else ""
    verdict = "take" if result["edge"] >= AI_MIN_EDGE else "skip"
    return (f"AI: {100 * result['p']:.0f}% win, edge {result['edge']:+.2f}R "
            f"→ {verdict} ({result['mode']})")


def record(result, symbol, pattern, bar_time, sl_dist, tp_dist, taken, order=None):
    """Append one scored trade to the journal (header written on first use)."""
    if not result.get("features"):
        return
    row = {"time": datetime.now().isoformat(timespec="seconds"), "symbol": symbol,
           "bar_time": bar_time, "strategy": pattern["strategy"], "pattern": pattern["type"],
           "direction": pattern["signal"], "mode": result["mode"],
           "p": "" if result["p"] is None else round(result["p"], 4),
           "edge": "" if result["edge"] is None else round(result["edge"], 4),
           "taken": int(taken), "order": order or "", "sl_dist": sl_dist,
           "rr": round(tp_dist / sl_dist, 3)}
    row.update({f"f_{k}": v for k, v in result["features"].items()})
    try:
        os.makedirs(os.path.dirname(JOURNAL), exist_ok=True)
        new = not os.path.exists(JOURNAL)
        with open(JOURNAL, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(row))
            if new:
                writer.writeheader()
            writer.writerow(row)
    except OSError as e:
        log_message(f"❌ AI journal write failed: {e}")


def retrain():
    """Weekly job: refit on the backtest dataset plus every closed live trade."""
    try:
        from ai.train import train
        m = train(quiet=True)
        log_message(f"🧠 AI model retrained: {m.meta['trades']} trades "
                    f"({m.meta['live_trades']} live)", True)
    except SystemExit as e:
        log_message(f"ℹ️ AI retrain skipped: {e}")
    except Exception as e:
        log_message(f"❌ AI retrain failed: {e}", True)
