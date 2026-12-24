# Multi-Strategy MT5 Trading Bot

An automated trading bot for **MetaTrader 5**. It looks for price-action
candlestick patterns on the H1 chart, filters them by trend, trading
session and signal strength, and places orders sized to your risk setting
with stop-loss and take-profit. A **Telegram** bot lets you control it, and a
**web dashboard** shows the account, the bot's results and its log.

It can run on a Windows PC next to MT5, or in **Docker**, which also works on a
Linux server.

> ⚠️ Trading carries real financial risk. Test on a **demo account** first and
> only risk money you can afford to lose. Past results do not predict future results.

---

## How it works

Every **15 minutes** (and once at startup) the bot:

1. **Skips the scan if** trading is paused (Telegram `/pause`), it is the
   weekend, or it is inside a news blackout window (08:30–09:30 and
   14:30–15:30 local time).
2. **Trails stops** on its own open positions once one is more than
   `TRAIL_TRIGGER_PROFIT` in profit.
3. **Checks each symbol** in `SYMBOL_SETTINGS`, skipping symbols that already
   have an open position:
   - fetches closed M15 / H1 / H4 candles
   - reads the **H1 trend** from higher highs and lows over the last 20 bars
   - finds candlestick patterns on H1 and keeps the strongest one that passes
     every filter below
4. **Places a market order** with SL/TP from `SYMBOL_SETTINGS`, sized to risk
   `RISK_PERCENT` of the balance, and sends a Telegram message.

**Filters a signal must pass:**

| Filter | Rule |
|---|---|
| Trend | **Reversal** patterns (pin bar, doji) trade *against* the H1 trend. **Continuation** patterns (engulfing, breakout) trade *with* it, or when the trend is neutral. |
| Session | EUR/GBP pairs trade only in London or New York; JPY pairs only in Tokyo or London; everything else at any time. |
| Strength | Pattern strength × strategy weight must be at least `MIN_SIGNAL_STRENGTH`. |
| Limits | At most `MAX_DAILY_TRADES` per day, one position per symbol, and the same H1 candle is never traded twice. |

When a signal is rejected, the log says why: `trend_mismatch`, `session_block` or `weak_signal`.

**Strategies** (in [strategies/](strategies/)):

| Strategy | Pattern(s) | Weight |
|---|---|---|
| Pin bar | hammer, shooting star | 1.0 |
| Engulfing | bullish / bearish engulfing | 1.2 |
| Breakout | close beyond the range of the previous bars | 1.3 |
| Doji reversal | bullish / bearish doji | 0.9 |
| Inside bar | inside bar | 0.8 |
| Outside bar | outside bar | 1.1 |

> **Note:** inside-bar and outside-bar signals are detected and logged, but
> **never traded**. They have no trend rule yet (`trend_allows()` in [main.py](main.py)).

**Safety:**
- Every hour the bot checks drawdown (equity below balance). It sends a warning at **5%**,
  and at **10%** it **closes all positions**.
- Lot size never goes above `MAX_LOT`.
- The bot only manages positions carrying its own `MAGIC_NUMBER`, so manual trades are never touched.

---

## Project layout

```
main.py                    entry point: connects to MT5, runs the scheduler + Telegram
config/settings.py         all trading settings (symbols, risk, sessions, weights)
data/market_data_handler.py   candle data + trend detection
strategies/                pattern detectors (base.py combines them)
trading/
  order_manager.py         lot sizing, placing orders, trailing stops
  risk_manager.py          drawdown monitor, emergency close
  session_manager.py       sessions, news blackouts, daily reset
  symbol_utils.py          pip size/value, volume rounding, filling mode
utils/
  logger.py                console + logs/bot.log + Telegram messages
  schedule_runner.py       15-min scans, hourly stats, daily reset
  telegram_control.py      Telegram commands
dashboard/                 read-only web dashboard (port 8080)
docker/, Dockerfile, docker-compose.yml   container setup (see DOCKER.md)
telegram_test.py           checks your Telegram token / chat id
```

---

## Setup

### 1. Create `.env`

Copy `.env.example` to `.env` and fill it in. **Never commit or share `.env`.**

| Variable | Needed for | Notes |
|---|---|---|
| `TELEGRAM_TOKEN` | Telegram | From @BotFather. Leave empty to run without Telegram. |
| `TELEGRAM_CHAT_ID` | Telegram | Your numeric chat ID: run `python telegram_test.py` after messaging your bot. Only this chat can send commands. |
| `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER` | optional | Leave empty to use the account already logged in to the terminal. The server name must match your broker's **exactly**. |
| `MT5_PATH` | optional | Path to `terminal64.exe`; already set inside Docker. |
| `VNC_PASSWORD` | Docker | Password for the MT5 screen in the browser (max 8 characters). |
| `TZ` | Docker | A time-zone **name** such as `Africa/Lagos` or `Europe/London`. Not `UTC+1`, which Linux reads as one hour *behind* UTC. |

### 2a. Run on Windows

Requires Windows, the MT5 terminal (logged in, **Algo Trading** on) and Python 3.10–3.12.

```bat
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Session and blackout times use the **PC's local clock**.

### 2b. Run in Docker (Windows PC or Linux server)

Everything runs in one container: MT5 under Wine, the bot, the dashboard and a
browser view of the MT5 screen.

```bash
docker compose up -d --build
```

Then open http://localhost:6080/vnc.html to see the MT5 screen and log in
once. Full details, including moving to a Linux server, are in **[DOCKER.md](DOCKER.md)**.

---

## Dashboard

Open **http://localhost:8080**. It refreshes every 5 seconds and shows:
- connection and Algo Trading status, and warnings when something blocks trading
- balance, equity, margin, today's profit/loss
- a cumulative profit/loss chart, win rate, profit factor and maximum drawdown
- open positions, results by strategy and by symbol, recent closed trades
- the bot's latest log lines

The dashboard is read-only and never places orders. It keeps its own copy of
your trades in `logs/deals.json`, because MT5 forgets past trades after a restart.

---

## Telegram commands

| Command | What it does |
|---|---|
| `/status` | Account balance/equity and bot state |
| `/positions` | List open positions |
| `/pause` / `/resume` | Stop / restart opening new trades. Open positions keep their SL/TP. |
| `/close_all` | Close every open position now |
| `/reset` | Reset today's trade counters |
| `/shutdown` | Stop the bot process |
| `/help` | Show the command list |

---

## Configuration

Everything is in [config/settings.py](config/settings.py):

| Setting | Default | Meaning |
|---|---|---|
| `SYMBOL_SETTINGS` | 16 symbols | Per symbol: `sl` / `tp` in pips, `min_tail_ratio` (pin bars), `breakout_min_range`. Symbol names must match your broker's (e.g. Exness uses an `m` suffix). |
| `RISK_PERCENT` | `1.0` | % of balance risked per trade (× strategy weight) |
| `MAX_LOT` | `0.1` | Hard cap on lot size |
| `MAX_DAILY_TRADES` | `8` | Trades per day |
| `MIN_SIGNAL_STRENGTH` | `1.0` | Minimum weighted pattern strength |
| `STRATEGY_WEIGHTS` | see table above | Bigger weight means stronger signal and bigger position |
| `TRAIL_TRIGGER_PROFIT` | `50` | Profit in account currency before the stop starts trailing |
| `MARKET_SESSIONS` | London 08–17, New York 13–22, Tokyo 00–09 | Local clock |
| `MAGIC_NUMBER` | `123456` | Tags this bot's orders |

Restart the bot after changing settings. In Docker, run `docker compose up -d --build`.

> **Small accounts:** if the risk-based lot is below the broker's minimum lot,
> the bot uses the minimum. On a very small balance that can risk much more
> than `RISK_PERCENT` per trade.

---

## Troubleshooting

| Message | Cause / fix |
|---|---|
| `IPC timeout` (-10005) | MT5 is not logged in yet, or a dialog is open. Log in through the MT5 screen (Docker) or the terminal. |
| `10026 AutoTrading disabled by server` | The **broker** has disabled automated trading for the account. Contact them; nothing in the bot can change it. |
| `10027 AutoTrading disabled by client` | Turn on the **Algo Trading** button in MT5. |
| `10019 no money` | Not enough free margin for the order. |
| `Invalid account` (MT5 log) | Wrong login or server name, or the account is inactive. |
| `Skipped … trend_mismatch / weak_signal / session_block` | Normal: a filter rejected the signal. |
| `Telegram error: ConnectTimeout` | No internet access to Telegram. Trading continues without it. |

Logs: `logs/bot.log` locally, or `docker compose logs -f bot` in Docker.
