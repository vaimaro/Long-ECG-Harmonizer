#!/bin/sh
# Long ECG Harmonizer in Docker, opened in your web browser.
#   ./leh-docker.sh [--rebuild] [--stop] [--x11] [RECORDINGS_DIR]
#
#   RECORDINGS_DIR  host folder with recordings (default: <repository>/data); listed in the Open dialog, exports go there
#   --rebuild       rebuild the image first (after updating the code)
#   --stop          stop the running application
#   --x11           Linux desktops only: run the original Qt desktop window on this X display instead
# Environment: LEH_PORT (browser port, default 5006).
set -e
START_DIR=$(pwd)
cd "$(dirname "$0")/.."   # repository root (Dockerfile, data folder)

PORT=${LEH_PORT:-5006}
DATA=./data
MODE=web
REBUILD=

while [ $# -gt 0 ]; do
    case "$1" in
        --x11) MODE=x11 ;;
        --rebuild) REBUILD=1 ;;
        --stop) docker stop long-ecg-harmonizer-web long-ecg-harmonizer-gui 2>/dev/null || true; exit 0 ;;
        -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) case "$1" in /*) DATA=$1 ;; *) DATA=$START_DIR/$1 ;; esac ;;
    esac
    shift
done

if [ "$MODE" = x11 ]; then
    IMAGE=long-ecg-harmonizer-gui:0.7.0; NAME=long-ecg-harmonizer-gui; TARGET=gui
else
    IMAGE=long-ecg-harmonizer-web:0.7.0; NAME=long-ecg-harmonizer-web; TARGET=web
fi

docker info >/dev/null 2>&1 || { echo "Docker is not running." >&2; exit 1; }
mkdir -p "$DATA"
DATA=$(cd "$DATA" && pwd)

if [ -n "$REBUILD" ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "Building the Docker image, this takes a few minutes the first time..."
    docker build --target "$TARGET" -t "$IMAGE" .
fi

docker rm -f "$NAME" >/dev/null 2>&1 || true

if [ "$MODE" = x11 ]; then
    [ -n "$DISPLAY" ] || { echo "--x11 needs DISPLAY to be set (a Linux desktop session)." >&2; exit 1; }
    # Give the container access to this X display only, through a cookie file
    # (avoids opening the display to everyone with `xhost +`).
    XAUTH=$(mktemp "${TMPDIR:-/tmp}/leh-docker.xauth.XXXXXX")
    trap 'rm -f "$XAUTH"' EXIT
    if command -v xauth >/dev/null 2>&1; then
        xauth nlist "$DISPLAY" | sed -e 's/^..../ffff/' | xauth -f "$XAUTH" nmerge - 2>/dev/null || true
    fi
    chmod 644 "$XAUTH"
    # Runs in the foreground: closing the window stops the container.
    docker run --rm --name "$NAME" \
        -e LEH_GUI_MODE=x11 \
        -e DISPLAY="$DISPLAY" \
        -e XAUTHORITY=/tmp/.leh.xauth \
        -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
        -v "$XAUTH:/tmp/.leh.xauth:ro" \
        -v "$DATA:/data" \
        -v leh-settings:/home/leh/.config \
        -v leh-numba-cache:/home/leh/.cache/numba \
        "$IMAGE"
    exit $?
fi

docker run -d --rm --name "$NAME" \
    -p "127.0.0.1:$PORT:5006" \
    -e LEH_ALLOWED_ORIGINS="localhost:$PORT,127.0.0.1:$PORT" \
    -v "$DATA:/data" \
    -v leh-web-settings:/home/leh/.config \
    -v leh-numba-cache:/home/leh/.cache/numba \
    "$IMAGE" >/dev/null

URL="http://localhost:$PORT/"
echo "Waiting for the application to start..."
i=0
until curl -s -o /dev/null "$URL"; do
    i=$((i + 1))
    if [ $i -gt 60 ]; then
        echo "The application did not start. Container log:" >&2
        docker logs "$NAME" >&2
        exit 1
    fi
    sleep 1
done

if [ "$(uname -s)" = Darwin ]; then
    open "$URL"
elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 &
fi
echo
echo "Long ECG Harmonizer is running at $URL"
echo "Recordings folder: $DATA"
echo "It keeps running after you close the browser tab. To stop it: ./docker/leh-docker.sh --stop"
