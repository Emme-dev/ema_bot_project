"""Read-only web dashboard: live MT5 terminal state + bot performance.

Runs as its own process (python -m dashboard.server) next to the bot and
attaches to the same, already logged-in MT5 terminal. It never sends orders.

    GET /                  -> the dashboard page
    GET /api/state?days=30&scope=bot|all  -> JSON snapshot
"""
import json
import os
import re
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import MetaTrader5 as mt5

from config.settings import (
    MAGIC_NUMBER, MAX_DAILY_TRADES, MAX_LOT, MT5_PATH, RISK_PERCENT,
    STRATEGY_WEIGHTS, SYMBOLS,
)
from trading.session_manager import get_active_session, is_market_open

PORT = int(os.getenv("DASHBOARD_PORT", "8080"))
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
LOG_FILE = os.path.join("logs", "bot.log")
JOURNAL_FILE = os.path.join("logs", "deals.json")
CACHE_SECONDS = 3
STALE_SCAN_MINUTES = 20          # the bot scans every 15 min

# Pattern "type" strings (order comments) -> strategy name
PATTERN_TO_STRATEGY = {
    "bullish_breakout": "breakout", "bearish_breakout": "breakout",
    "doji_bearish_reversal": "doji_reversal", "doji_bullish_reversal": "doji_reversal",
    "bullish_engulfing": "engulfing", "bearish_engulfing": "engulfing",
    "inside_bar_bullish": "inside_bar", "inside_bar_bearish": "inside_bar",
    "outside_bar_bullish": "outside_bar", "outside_bar_bearish": "outside_bar",
    "hammer": "pin_bar", "shooting_star": "pin_bar",
    "ema_pullback_bullish": "ema_pullback", "ema_pullback_bearish": "ema_pullback",
}

_mt5_lock = threading.Lock()     # the MT5 library is not documented as thread-safe
_cache = {}
_connected = False


# ---------------------------------------------------------------- MT5 access
def _ensure_connected():
    """Attach to the running terminal. No login: that would switch accounts."""
    global _connected
    if _connected and mt5.terminal_info() is not None:
        return True
    _connected = bool(mt5.initialize(path=MT5_PATH) if MT5_PATH else mt5.initialize())
    return _connected


def _strategy_from_comment(comment):
    c = (comment or "").lower()
    for pattern in sorted(PATTERN_TO_STRATEGY, key=len, reverse=True):
        if pattern in c:
            return PATTERN_TO_STRATEGY[pattern]
    for strategy in sorted(STRATEGY_WEIGHTS, key=len, reverse=True):
        if c.startswith(strategy):  # older "STRATEGY_PATTERN" comments
            return strategy
    return "manual/other"


def _ts(seconds):
    """MT5 times are trade-server wall-clock time stored as epoch seconds."""
    return datetime.fromtimestamp(seconds, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def _server_now():
    for symbol in SYMBOLS[:5]:
        tick = mt5.symbol_info_tick(symbol)
        if tick and tick.time:
            return tick.time
    return int(time.time())


_DEAL_FIELDS = ("ticket", "position_id", "time", "type", "entry", "symbol", "volume",
                "price", "profit", "commission", "swap", "fee", "magic", "comment")


def _load_journal():
    try:
        with open(JOURNAL_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_journal(journal):
    tmp = JOURNAL_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(journal, f)
    os.replace(tmp, JOURNAL_FILE)


def _account_deals(login):
    """This account's trade deals: MT5 history merged into the local journal.

    A restarted MT5 terminal does not reload past trade history for the API,
    so every deal seen is also kept in logs/deals.json (persistent volume).
    """
    journal = _load_journal()
    deals = mt5.history_deals_get(datetime(2000, 1, 1), datetime.now() + timedelta(days=2)) or []
    added = False
    for d in deals:
        if d.type not in (mt5.DEAL_TYPE_BUY, mt5.DEAL_TYPE_SELL):
            continue  # balance, credit, commission rows etc.
        key = f"{login}:{d.ticket}"
        if key not in journal:
            journal[key] = dict({f: getattr(d, f, 0) for f in _DEAL_FIELDS}, login=login)
            added = True
    if added:
        _save_journal(journal)
    return [d for d in journal.values() if d["login"] == login]


def _closed_trades(login):
    """Group deals by position into closed trades (oldest first)."""
    positions = defaultdict(lambda: {"in": None, "outs": [], "net": 0.0})
    for d in sorted(_account_deals(login), key=lambda d: (d["time"], d["ticket"])):
        p = positions[d["position_id"]]
        p["net"] += d["profit"] + d["commission"] + d["swap"] + d["fee"]
        if d["entry"] == mt5.DEAL_ENTRY_IN:
            p["in"] = d
        else:
            p["outs"].append(d)

    trades = []
    for pid, p in positions.items():
        if not p["outs"] or p["in"] is None:
            continue  # still open, or opened before the available history
        opened, last = p["in"], p["outs"][-1]
        trades.append({
            "position": pid,
            "symbol": opened["symbol"],
            "direction": "BUY" if opened["type"] == mt5.DEAL_TYPE_BUY else "SELL",
            "volume": opened["volume"],
            "open_price": opened["price"],
            "close_price": last["price"],
            "open_time": opened["time"],
            "close_time": last["time"],
            "strategy": _strategy_from_comment(opened["comment"]),
            "bot": opened["magic"] == MAGIC_NUMBER,
            "net": round(p["net"], 2),
        })
    trades.sort(key=lambda t: t["close_time"])
    return trades


def _stats(trades):
    wins = [t["net"] for t in trades if t["net"] > 0]
    losses = [t["net"] for t in trades if t["net"] <= 0]
    gross_win, gross_loss = sum(wins), -sum(losses)
    cum = peak = max_dd = 0.0
    for t in trades:
        cum += t["net"]
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(100 * len(wins) / len(trades), 1) if trades else None,
        "net": round(sum(t["net"] for t in trades), 2),
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "avg_win": round(gross_win / len(wins), 2) if wins else None,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else None,
        "best": max((t["net"] for t in trades), default=None),
        "worst": min((t["net"] for t in trades), default=None),
        "max_drawdown": round(max_dd, 2),
    }


def _breakdown(trades, key):
    groups = defaultdict(list)
    for t in trades:
        groups[t[key]].append(t)
    rows = []
    for name, ts in groups.items():
        s = _stats(ts)
        rows.append({"name": name, "trades": s["trades"], "win_rate": s["win_rate"], "net": s["net"]})
    return sorted(rows, key=lambda r: r["net"], reverse=True)


# ----------------------------------------------------------------- bot log
_LOG_TIME = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]")


def _log_tail(max_bytes=64_000, max_lines=60):
    try:
        with open(LOG_FILE, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - max_bytes))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [l for l in lines if l.strip()][-max_lines:] if lines else []


def _bot_status(lines):
    def last_time(pred):
        for line in reversed(lines):
            m = _LOG_TIME.match(line)
            if m and pred(line):
                return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        return None

    last_scan = last_time(lambda l: "Running Bot" in l)
    paused_at = last_time(lambda l: "Trading paused" in l)
    resumed_at = last_time(lambda l: "Trading resumed" in l or "Starting Multi-Strategy Bot" in l)
    errors = [l for l in lines if "❌" in l]
    today = datetime.now().strftime("[%Y-%m-%d")
    loss_limit = any(l.startswith(today) and "Daily loss limit reached" in l for l in lines)
    age = max(0.0, (datetime.now() - last_scan).total_seconds() / 60) if last_scan else None
    return {
        "last_scan": last_scan.strftime("%Y-%m-%d %H:%M:%S") if last_scan else None,
        "minutes_since_scan": round(age, 1) if age is not None else None,
        "stale": age is None or age > STALE_SCAN_MINUTES,
        "paused": bool(paused_at and (not resumed_at or paused_at > resumed_at)),
        "last_error": errors[-1] if errors else None,
        "loss_limit_hit": loss_limit,
    }


# ------------------------------------------------------------------ snapshot
def build_state(days, scope):
    lines = _log_tail()
    state = {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "bot": _bot_status(lines),
        "log": lines,
        "session": get_active_session(),
        "market_open": is_market_open(),
        "settings": {
            "risk_percent": RISK_PERCENT, "max_daily_trades": MAX_DAILY_TRADES,
            "max_lot": MAX_LOT, "symbols": len(SYMBOLS), "magic": MAGIC_NUMBER,
        },
        "connected": False,
    }

    with _mt5_lock:
        if not _ensure_connected():
            state["error"] = f"MT5 not reachable: {mt5.last_error()}"
            return state
        acc, term = mt5.account_info(), mt5.terminal_info()
        if acc is None or term is None:
            state["error"] = f"MT5 not logged in: {mt5.last_error()}"
            return state
        positions = mt5.positions_get() or []
        trades = _closed_trades(acc.login)
        now = _server_now()

    state["connected"] = bool(term.connected)
    state["account"] = {
        "login": acc.login, "server": acc.server, "currency": acc.currency,
        "balance": acc.balance, "equity": acc.equity, "profit": acc.profit,
        "margin": acc.margin, "margin_free": acc.margin_free,
        "margin_level": round(acc.margin_level, 1) if acc.margin else None,
        "leverage": acc.leverage,
        "demo": acc.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO,
        "trade_allowed": acc.trade_allowed,
        "expert_allowed": acc.trade_expert,     # False -> retcode 10026
    }
    state["terminal"] = {
        "algo_trading": term.trade_allowed,      # the "Algo Trading" button
        "ping_ms": round(term.ping_last / 1000, 1) if term.ping_last else None,
        "build": term.build, "broker": acc.company,
    }
    state["positions"] = [{
        "ticket": p.ticket, "symbol": p.symbol,
        "direction": "BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL",
        "volume": p.volume, "open_price": p.price_open, "price": p.price_current,
        "sl": p.sl, "tp": p.tp, "profit": round(p.profit + p.swap, 2),
        "opened": _ts(p.time), "strategy": _strategy_from_comment(p.comment),
        "bot": p.magic == MAGIC_NUMBER,
    } for p in positions]

    if scope == "bot":
        trades = [t for t in trades if t["bot"]]
    today = datetime.fromtimestamp(now, tz=timezone.utc).date()
    today_trades = [t for t in trades
                    if datetime.fromtimestamp(t["close_time"], tz=timezone.utc).date() == today]
    if days > 0:
        trades = [t for t in trades if t["close_time"] >= now - days * 86400]

    cum, curve = 0.0, []
    for t in trades:
        cum += t["net"]
        curve.append({"t": _ts(t["close_time"]), "symbol": t["symbol"],
                      "net": t["net"], "cum": round(cum, 2)})

    state["performance"] = _stats(trades)
    state["today"] = {"trades": len(today_trades), "net": round(sum(t["net"] for t in today_trades), 2)}
    state["curve"] = curve
    state["by_strategy"] = _breakdown(trades, "strategy")
    state["by_symbol"] = _breakdown(trades, "symbol")
    state["recent"] = [dict(t, open_time=_ts(t["open_time"]), close_time=_ts(t["close_time"]))
                       for t in reversed(trades[-25:])]
    return state


def cached_state(days, scope):
    key = (days, scope)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    state = build_state(days, scope)
    _cache[key] = (time.monotonic(), state)
    return state


# -------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            with open(os.path.join(STATIC_DIR, "index.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif url.path == "/api/state":
            q = parse_qs(url.query)
            try:
                days = max(0, min(3650, int(q.get("days", ["30"])[0])))
            except ValueError:
                days = 30
            scope = "all" if q.get("scope", ["bot"])[0] == "all" else "bot"
            try:
                body = json.dumps(cached_state(days, scope), default=str).encode()
                self._send(200, body, "application/json")
            except Exception as e:  # keep serving; show the problem on the page
                self._send(500, json.dumps({"error": f"{type(e).__name__}: {e}"}).encode(),
                           "application/json")
        else:
            self._send(404, b"not found", "text/plain")

    def log_message(self, *args):
        pass  # no per-request access log


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"[dashboard] serving on port {PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    main()
