# syntax=docker/dockerfile:1
#
# All-in-one image: virtual display + MetaTrader 5 terminal + Windows Python,
# all running under Wine, plus a browser VNC page to see the terminal.
# The MetaTrader5 Python package is Windows-only, hence Wine.
#
FROM debian:bookworm-slim

ARG PYTHON_VERSION=3.11.9
# Wine is pinned on purpose (tested Dec 2026, MT5 build 6416):
#  - Wine 11.0 "stable" and 10.0: MT5 installer stops with "A debugger has been found
#    running in your system". Current MT5 needs Wine >= 11.7 with a Windows 11 profile.
#  - 11.10 is the newest devel release with both amd64 AND i386 packages published.
# Don't bump without testing the MT5 install.
ARG WINE_BRANCH=devel
ARG WINE_VERSION=11.10~bookworm-1

ENV DEBIAN_FRONTEND=noninteractive \
    WINEPREFIX=/home/trader/.wine \
    WINEARCH=win64 \
    WINEDEBUG=-all \
    WINEDLLOVERRIDES="mscoree,mshtml=" \
    DISPLAY=:99 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    WIN_PYTHON=/opt/winpython/python.exe \
    MT5_PATH="C:\\Program Files\\MetaTrader 5\\terminal64.exe" \
    MT5_INSTALLER_URL=https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe \
    MT5_INIT_RETRIES=1000 \
    TZ=UTC

# --- System packages: Wine (WineHQ stable), virtual display, VNC, supervisor ---
RUN echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-retries \
 && dpkg --add-architecture i386 \
 && apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates wget gnupg unzip tzdata \
 && mkdir -pm755 /etc/apt/keyrings \
 && wget -qO /etc/apt/keyrings/winehq-archive.key https://dl.winehq.org/wine-builds/winehq.key \
 && wget -qNP /etc/apt/sources.list.d/ https://dl.winehq.org/wine-builds/debian/dists/bookworm/winehq-bookworm.sources \
 && apt-get update \
 && apt-get install -y --install-recommends \
      "winehq-${WINE_BRANCH}=${WINE_VERSION}" "wine-${WINE_BRANCH}=${WINE_VERSION}" \
      "wine-${WINE_BRANCH}-amd64=${WINE_VERSION}" "wine-${WINE_BRANCH}-i386=${WINE_VERSION}" \
 && apt-get install -y --no-install-recommends \
      xvfb xauth x11vnc fluxbox novnc websockify supervisor procps \
 && rm -rf /var/lib/apt/lists/*

# --- Non-root user that owns the Wine prefix ---
RUN useradd -m -u 1000 -s /bin/bash trader \
 && mkdir -p /opt/winpython /app/logs \
 && chown -R trader:trader /opt/winpython /app

USER trader

# --- Create the 64-bit Wine prefix, set up the way MT5 needs it ---
#  - Windows 11 profile (MT5 refuses older profiles on current builds)
#  - no AeDebug debugger registered (MT5's anti-debugger check looks for one)
RUN xvfb-run -a wineboot --init && wineserver -w \
 && wine reg add 'HKCU\Software\Wine' /v Version /d win11 /f \
 && (wine reg delete 'HKLM\Software\Microsoft\Windows NT\CurrentVersion\AeDebug' /v Debugger /f || true) \
 && wineserver -w

# --- Windows Python (embeddable build: no GUI installer needed) + pip ---
RUN set -eux; \
    tag="$(echo "$PYTHON_VERSION" | awk -F. '{print $1$2}')"; \
    cd /tmp; \
    wget -q "https://www.python.org/ftp/python/${PYTHON_VERSION}/python-${PYTHON_VERSION}-embed-amd64.zip" -O py.zip; \
    unzip -q py.zip -d /opt/winpython; rm py.zip; \
    # Enable site-packages and make Z:\app importable (._pth ignores PYTHONPATH)
    printf 'python%s.zip\r\n.\r\nLib\\site-packages\r\nZ:\\app\r\nimport site\r\n' "$tag" > "/opt/winpython/python${tag}._pth"; \
    wget -q https://bootstrap.pypa.io/get-pip.py -O get-pip.py; \
    wine "$WIN_PYTHON" get-pip.py --no-warn-script-location; rm get-pip.py; \
    wineserver -w

# --- Python dependencies (into the Windows Python) ---
COPY --chown=trader:trader requirements.txt docker/constraints-wine.txt /tmp/
RUN wine "$WIN_PYTHON" -m pip install --no-cache-dir --no-warn-script-location \
      -r Z:/tmp/requirements.txt -c Z:/tmp/constraints-wine.txt \
 && wine "$WIN_PYTHON" -c "import MetaTrader5, pandas, telegram, schedule, dotenv; import numpy, MetaTrader5 as m; print('windows python deps OK, numpy', numpy.__version__, 'MetaTrader5', m.__version__)" \
 && wineserver -w

# --- Container scripts + bot code ---
USER root
COPY docker/ /opt/docker/
RUN sed -i 's/\r$//' /opt/docker/*.sh /opt/docker/*.conf && chmod +x /opt/docker/*.sh \
 && ln -sf /opt/docker/supervisord.conf /etc/supervisor/supervisord.conf
COPY --chown=trader:trader . /app

WORKDIR /app
EXPOSE 6080 8080
VOLUME ["/home/trader/.wine", "/app/logs", "/app/backtest_data"]

ENTRYPOINT ["/opt/docker/entrypoint.sh"]
