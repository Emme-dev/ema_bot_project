# Running the bot in Docker

One container holds everything: a virtual screen, the MetaTrader 5 terminal and
Windows Python (both under Wine), and the bot. The same image runs on Windows
(Docker Desktop) and on a Linux x86-64 server.

## 1. Configure

Copy `.env.example` to `.env` (or add the missing keys to your existing `.env`):

| Key | Needed | Notes |
|---|---|---|
| `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` | yes | as before |
| `VNC_PASSWORD` | recommended | password for the MT5 screen page; random one is printed in the logs if empty |
| `TZ` | recommended | session/blackout times use this clock, e.g. `Africa/Lagos`, `Europe/London`, `UTC` |
| `MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER` | optional | log in automatically instead of through the screen |

## 2. Start

```bash
docker compose up -d --build
docker compose logs -f          # watch the bot
```

The first start downloads and installs MT5 (a few minutes). The bot then
waits, retrying every ~75 s, until the terminal is logged in.

## 3. Log in to MT5 once

Open <http://localhost:6080/vnc.html>, enter `VNC_PASSWORD`, then in the terminal:

1. Close the "open an account" wizard if it is showing (it blocks the bot).
2. **File > Login to Trade Account**: search your broker's server (e.g. Exness), log in.
3. Make sure the **Algo Trading** toolbar button is ON (green), or orders are rejected.

The login, Algo Trading setting and MT5 install are stored in the `mt5-wine`
volume, so they survive restarts and rebuilds. Within ~1 minute the logs show
`✅ Connected to MT5`.

## Dashboard

Open <http://localhost:8080> for a read-only view of the terminal and the bot's
performance, refreshed every 5 seconds:

* account balance, equity, margin, and whether automated trading is allowed
  (by the Algo Trading button and by the broker)
* cumulative P/L chart, win rate, profit factor, drawdown (bot-only or all trades, 1D to all time)
* open positions, results per strategy and per symbol, recent closed trades
* bot status (last scan, paused, latest errors) and the last log lines

It never places or changes orders. MT5 does not keep past trades after a
terminal restart, so the dashboard saves every deal it sees to `logs/deals.json`
(in the `bot-logs` volume). Trades closed while the dashboard was not running
and before the next MT5 restart are not in that file.

## Everyday commands

```bash
docker compose logs -f bot                          # follow logs
docker compose restart                              # restart everything
docker exec ema-trading-bot supervisorctl status    # see each process
docker exec ema-trading-bot supervisorctl restart bot   # restart only the bot
docker compose down                                 # stop (keeps volumes)
```

Telegram `/shutdown` stops only the bot process; `supervisorctl start bot` or
`docker compose restart` brings it back.

## Moving to a Linux server

* Needs an **x86-64** server (not ARM), ~2 GB RAM free, ~8 GB disk.
* Install Docker, copy this folder (with your `.env`), run `docker compose up -d --build`.
* The MT5 screen is bound to the server's localhost on purpose. Reach it via an SSH tunnel:
  `ssh -L 6080:localhost:6080 -L 8080:localhost:8080 user@your-server`, then open
  <http://localhost:6080/vnc.html> (MT5) and <http://localhost:8080> (dashboard).
* The local login does not move with you: log in once again on the server
  (or set `MT5_LOGIN` / `MT5_PASSWORD` / `MT5_SERVER`).

## Version pins (don't change casually)

Tested December 2026 with MT5 build 6416:

* **Wine 11.10 (devel)**, with a Windows 11 profile. Wine 10.0 and 11.0 make the MT5
  installer stop with "A debugger has been found running in your system".
* **MetaTrader5 5.0.6231**, **numpy < 2** (see `docker/constraints-wine.txt`).
