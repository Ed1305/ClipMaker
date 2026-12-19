"""Engine entry point: python -m clickmaker.main --port 0 --data-dir <dir>
Prints `CLICKMAKER_READY port=<n>` once listening so Electron knows where to connect."""
from __future__ import annotations

import argparse
import os
import secrets
import socket
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--token", default=None)
    a = ap.parse_args()

    os.environ["CLICKMAKER_TOKEN"] = a.token or os.environ.get("CLICKMAKER_TOKEN") or secrets.token_hex(16)
    from . import config
    config.set_data_dir(a.data_dir or config.default_data_dir())
    from . import db, obs, social
    db.init()
    social.Scheduler().start()
    obs.start()

    import uvicorn
    from .api import app

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", a.port))
    port = sock.getsockname()[1]
    print(f"CLICKMAKER_READY port={port}", flush=True)
    cfg = uvicorn.Config(app, log_level="warning", access_log=False)
    server = uvicorn.Server(cfg)
    server.run(sockets=[sock])


if __name__ == "__main__":
    sys.exit(main())
