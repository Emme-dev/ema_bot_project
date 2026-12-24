#!/bin/bash
# Runs as "trader": installs MT5 into the Wine prefix on first start, then runs the bot.
set -euo pipefail

# The container clock is already set from TZ via /etc/localtime (entrypoint.sh).
# Windows programs under Wine misread Linux TZ names such as "Africa/Lagos"
# and fall back to UTC, so drop TZ and let Wine use /etc/localtime.
unset TZ

# Wait for the virtual display
for _ in $(seq 1 30); do
    [ -S /tmp/.X11-unix/X99 ] && break
    sleep 1
done

MT5_EXE_UNIX="$(winepath -u "${MT5_PATH}")"

if [ ! -f "${MT5_EXE_UNIX}" ]; then
    echo "[setup] MetaTrader 5 not found, installing (first start only, takes a few minutes)..."
    wget -q -O /tmp/mt5setup.exe "${MT5_INSTALLER_URL}"
    wine /tmp/mt5setup.exe /auto &
    for _ in $(seq 1 180); do
        [ -f "${MT5_EXE_UNIX}" ] && break
        sleep 5
    done
    if [ ! -f "${MT5_EXE_UNIX}" ]; then
        echo "[setup] ERROR: MT5 install did not produce ${MT5_EXE_UNIX}"
        exit 1
    fi
    echo "[setup] MetaTrader 5 installed. Letting the installer finish..."
    sleep 30
    rm -f /tmp/mt5setup.exe
fi

cd /app
echo "[bot] starting main.py under Windows Python (Wine)"
exec wine "${WIN_PYTHON}" main.py
