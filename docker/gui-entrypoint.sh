#!/bin/sh
# Container entry point for the desktop application.
#   LEH_GUI_MODE=browser (default)  start a virtual display and serve it at http://<host>:6080/vnc.html
#   LEH_GUI_MODE=x11                draw on the host X server given by DISPLAY (Linux hosts)
# Any arguments are passed to the application (e.g. a recording path under /data to open).
set -e

APP="python -m long_ecg_harmonizer.app"

if [ "${LEH_GUI_MODE}" = "x11" ]; then
    if [ -z "${DISPLAY}" ]; then
        echo "LEH_GUI_MODE=x11 but DISPLAY is not set" >&2
        exit 1
    fi
    exec $APP "$@"
fi

DISP=:99
NOVNC_PORT=${NOVNC_PORT:-6080}

cleanup() {
    kill $(jobs -p) 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 143' INT TERM

Xvfb $DISP -screen 0 "${SCREEN_SIZE}x24" -nolisten tcp >/tmp/xvfb.log 2>&1 &
i=0
while [ ! -S /tmp/.X11-unix/X99 ]; do
    i=$((i + 1))
    if [ $i -gt 100 ]; then
        echo "Virtual display did not start:" >&2
        cat /tmp/xvfb.log >&2
        exit 1
    fi
    sleep 0.1
done
export DISPLAY=$DISP

openbox >/tmp/openbox.log 2>&1 &

# VNC listens only inside the container; websockify is the one exposed port.
if [ -n "${VNC_PASSWORD}" ]; then
    x11vnc -storepasswd "${VNC_PASSWORD}" /tmp/vncpass >/dev/null 2>&1
    VNC_AUTH="-rfbauth /tmp/vncpass"
else
    VNC_AUTH="-nopw"
fi
x11vnc -display $DISP -localhost -rfbport 5900 -forever -shared -quiet $VNC_AUTH >/tmp/x11vnc.log 2>&1 &
websockify --web /usr/share/novnc "${NOVNC_PORT}" localhost:5900 >/tmp/websockify.log 2>&1 &

echo "Long ECG Harmonizer is running."
echo "Open http://localhost:${NOVNC_PORT}/vnc.html?autoconnect=1&resize=scale in your browser."
echo "Your recordings are under /data. Closing the application stops the container."

# When the app exits, the EXIT trap stops the display servers; `docker stop` is forwarded to the app.
set +e
$APP "$@" &
app=$!
trap 'kill -TERM $app 2>/dev/null' INT TERM
wait $app
status=$?
if kill -0 $app 2>/dev/null; then
    wait $app
    status=$?
fi
exit $status
