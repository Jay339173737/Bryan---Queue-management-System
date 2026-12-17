"""Entry point for running the QFlow Queue Management System.

Usage:
    python run.py
"""
import os
import socket
import sys

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(ROOT_DIR, "app")

if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import app as qflow_app  # noqa: E402


if __name__ == "__main__":
    try:
        lan_ip = socket.gethostbyname(socket.gethostname())
        print(f"Local Development: http://{lan_ip}:5001")
    except Exception:
        pass

    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    port = int(os.environ.get("PORT", "5001"))
    print(f"Server Starting on http://localhost:{port} (debug={debug_mode})...")
    qflow_app.socketio.run(
        qflow_app.app,
        debug=debug_mode,
        host="0.0.0.0",
        port=port,
        allow_unsafe_werkzeug=True,
    )
