#!/bin/bash
# Run the backtester inside the container (as "trader", from /app).
#   docker exec -u trader ema-trading-bot /opt/docker/backtest.sh fetch --days 365
#   docker exec -u trader ema-trading-bot /opt/docker/backtest.sh run --stops both
#   docker exec -u trader ema-trading-bot /opt/docker/backtest.sh train   # AI filter
set -euo pipefail
unset TZ   # Windows Python under Wine misreads Linux TZ names
cd /app
case "${1:-run}" in
    fetch) shift; wine "${WIN_PYTHON}" -m backtest.fetch_data "$@" 2>&1 | grep -v '^ALSA' ;;
    run)   shift; wine "${WIN_PYTHON}" -m backtest.run "$@" 2>&1 | grep -v '^ALSA' ;;
    train) shift; wine "${WIN_PYTHON}" -m ai.train "$@" 2>&1 | grep -v '^ALSA' ;;
    *)     echo "usage: backtest.sh fetch|run|train [options]   (add --help for options)"; exit 2 ;;
esac
