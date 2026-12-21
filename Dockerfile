# Long ECG Harmonizer in a container. Four targets share one base:
#
#   web            the application in the browser (Panel), with the features of the desktop application
#     Easiest: run docker\leh-docker.bat (Windows) or ./docker/leh-docker.sh (Linux/macOS), or `docker compose up leh-web`.
#     By hand:  see the web stage below.
#
#   gui            the original Qt desktop application, on a host X11 display (./docker/leh-docker.sh --x11)
#                  or streamed to a browser with noVNC (`docker compose up leh-gui`,
#                  then open http://localhost:6080/vnc.html?autoconnect=1&resize=scale)
#
#   api            HTTP API (FastAPI) and background worker (Dramatiq) for pipelines, one image for both
#     `docker compose -f docker/api.compose.yml up --build -d`, then open http://localhost:8000/docs
#
#   cli (default)  headless harmonization
#     docker build -t leh .
#     docker run --rm -v /data:/data leh harmonize /data/cohort --out /data/harmonized
#     Or with Compose: put recordings in ./data/in, then `docker compose run --rm leh`.

# Bookworm is pinned so the Debian package names below stay valid.
FROM python:3.12-slim-bookworm AS base

# LightGBM's Linux wheel needs the OpenMP runtime, which the slim image does not include.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .

# Run as an unprivileged user.
RUN useradd --create-home --uid 1000 leh

ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app


# ---------------------------------------------------------------- desktop application (Qt; X11 or noVNC)
FROM base AS gui

# Qt 6 (xcb platform plugin) runtime libraries, fonts, and the virtual display + browser viewer:
# Xvfb (X server in memory), openbox (window manager), x11vnc (VNC server), noVNC/websockify (VNC in a browser).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libgl1 libegl1 libglib2.0-0 libdbus-1-3 libfontconfig1 libfreetype6 \
        libx11-xcb1 libxkbcommon0 libxkbcommon-x11-0 libxrender1 libxi6 libsm6 libice6 \
        libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
        libxcb-render-util0 libxcb-shape0 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 \
        fonts-dejavu-core \
        xvfb openbox x11vnc novnc websockify \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir -r requirements.txt
COPY long_ecg_harmonizer ./long_ecg_harmonizer
COPY docker/gui-entrypoint.sh /usr/local/bin/leh-gui
# Strip Windows line endings in case the script was checked out with CRLF.
RUN sed -i 's/\r$//' /usr/local/bin/leh-gui && chmod 755 /usr/local/bin/leh-gui \
    && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix \
    && mkdir -p /data /home/leh/.config /home/leh/.cache/numba \
    && chown leh:leh /data /home/leh/.config /home/leh/.cache /home/leh/.cache/numba

USER leh
# File dialogs start in /data, where the host's recordings are mounted.
WORKDIR /data
# Numba's compiled cache and the app's settings (recent files, last folder) live in volumes,
# so the ~20 s first-run compilation happens only once.
ENV NUMBA_CACHE_DIR=/home/leh/.cache/numba \
    LEH_GUI_MODE=browser \
    SCREEN_SIZE=1680x1050 \
    QT_X11_NO_MITSHM=1
VOLUME ["/home/leh/.config", "/home/leh/.cache/numba"]
EXPOSE 6080
ENTRYPOINT ["leh-gui"]


# ---------------------------------------------------------------- browser version (Panel)
#   docker build --target web -t long-ecg-harmonizer-web .
#   docker run --rm -p 127.0.0.1:5006:5006 -v "$PWD/data:/data" long-ecg-harmonizer-web
#   then open http://localhost:5006
FROM base AS web
COPY docker/requirements-web.txt .
RUN pip install --no-cache-dir -r requirements-web.txt
COPY long_ecg_harmonizer ./long_ecg_harmonizer
RUN mkdir -p /data /home/leh/.config /home/leh/.cache/numba \
    && chown leh:leh /data /home/leh/.config /home/leh/.cache /home/leh/.cache/numba
USER leh
WORKDIR /data
# Listen on all container interfaces; publish the port on 127.0.0.1 only (see docker run above).
# LEH_ALLOWED_ORIGINS must list the host:port the browser uses, if not localhost:5006.
ENV NUMBA_CACHE_DIR=/home/leh/.cache/numba \
    LEH_DATA_DIR=/data \
    LEH_WEB_ADDRESS=0.0.0.0 \
    LEH_WEB_PORT=5006
# Recent files (config) and Numba's compiled cache survive container restarts.
VOLUME ["/home/leh/.config", "/home/leh/.cache/numba"]
EXPOSE 5006
ENTRYPOINT ["python", "-m", "long_ecg_harmonizer.web"]



# ---------------------------------------------------------------- HTTP API and worker
#   The API runs the default command (uvicorn); the worker runs
#   `dramatiq long_ecg_harmonizer.api.tasks --processes 2 --threads 1 --queues leh` (see docker/api.compose.yml).
FROM base AS api
COPY docker/requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY long_ecg_harmonizer ./long_ecg_harmonizer
# /data/api: job folders, shared by the API and the workers (a volume).
RUN mkdir -p /data/api /home/leh/.cache/numba \
    && chown -R leh:leh /data /home/leh/.cache
USER leh
# dramatiq_queue_prefetch=1: a worker process takes one job at a time from the queue (Dramatiq's
# default of 2 would make a second job wait behind the first one while another process is idle).
ENV NUMBA_CACHE_DIR=/home/leh/.cache/numba \
    LEH_API_DATA_DIR=/data/api \
    dramatiq_queue_prefetch=1
EXPOSE 8000
CMD ["uvicorn", "long_ecg_harmonizer.api.app:app", "--host", "0.0.0.0", "--port", "8000"]


# ---------------------------------------------------------------- headless CLI (default target)
FROM base AS cli
RUN grep -v -E "PySide6|pyqtgraph" requirements.txt > req-cli.txt \
    && pip install --no-cache-dir -r req-cli.txt
COPY long_ecg_harmonizer ./long_ecg_harmonizer
USER leh
ENV NUMBA_CACHE_DIR=/tmp/numba
ENTRYPOINT ["python", "-m", "long_ecg_harmonizer.cli"]
CMD ["--help"]
