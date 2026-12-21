"""python -m long_ecg_harmonizer.web  -> serve the browser front end.

Environment:
  LEH_DATA_DIR         folder searched for recordings (default: /data if it exists, else the current folder)
  LEH_WEB_PORT         port inside the container / on this computer (default 5006)
  LEH_WEB_ADDRESS      address to listen on (default 127.0.0.1; the container uses 0.0.0.0)
  LEH_ALLOWED_ORIGINS  comma-separated host:port values browsers may connect from
                       (default localhost:<port>,127.0.0.1:<port>)
"""
import os
import threading

import panel as pn

from .app import create_app
from .common import RESOURCES, warmup


def main():
    port = int(os.environ.get("LEH_WEB_PORT", "5006"))
    address = os.environ.get("LEH_WEB_ADDRESS", "127.0.0.1")
    origins = os.environ.get("LEH_ALLOWED_ORIGINS", f"localhost:{port},127.0.0.1:{port}")
    threading.Thread(target=warmup, daemon=True).start()
    print(f"Long ECG Harmonizer (web) on http://localhost:{port}", flush=True)
    pn.serve({"/": create_app}, port=port, address=address, show=False, title="Long ECG Harmonizer",
             websocket_origin=[o.strip() for o in origins.split(",") if o.strip()],
             static_dirs={"resources": str(RESOURCES)})


if __name__ == "__main__":
    main()
