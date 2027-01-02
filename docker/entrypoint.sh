#!/bin/bash
# Runs as root: sets the clock zone and VNC password, then hands over to supervisord
# (which runs every program as the non-root "trader" user).
set -euo pipefail

# Time zone: the bot's sessions/blackouts use local time, so match your old PC via TZ in .env
if [ -f "/usr/share/zoneinfo/${TZ}" ]; then
    ln -sf "/usr/share/zoneinfo/${TZ}" /etc/localtime
    echo "${TZ}" > /etc/timezone
else
    echo "WARNING: unknown TZ '${TZ}', using UTC"
fi

# VNC password (noVNC page). Generate one if not set.
mkdir -p /home/trader/.vnc
if [ -z "${VNC_PASSWORD:-}" ]; then
    VNC_PASSWORD="$(head -c 12 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 8)"
    echo "=================================================="
    echo " VNC_PASSWORD not set; generated: ${VNC_PASSWORD}"
    echo "=================================================="
fi
x11vnc -storepasswd "${VNC_PASSWORD}" /home/trader/.vnc/passwd >/dev/null
mkdir -p /app/backtest_data
chown -R trader:trader /home/trader/.vnc /app/logs /app/backtest_data
# Named volumes are created as root on some hosts
chown trader:trader /home/trader/.wine 2>/dev/null || true

exec /usr/bin/supervisord -c /opt/docker/supervisord.conf
