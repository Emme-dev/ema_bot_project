#!/bin/bash
# Runs as "trader": starts the read-only web dashboard once MT5 is running.
set -euo pipefail

# Windows Python under Wine misreads Linux TZ names; /etc/localtime is already set.
unset TZ

# Wait until the bot has installed and launched the terminal, so the dashboard
# never starts MT5 itself (e.g. half-way through the first-run install).
until pgrep -f terminal64.exe >/dev/null; do sleep 5; done

exec wine "${WIN_PYTHON}" -m dashboard.server
