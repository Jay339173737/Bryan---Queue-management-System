import os
import socket
import sys

# Ensure app/ directory is on sys.path whether run directly or via run.py
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

# 1. Load .env and Flask settings first (before payments or other env readers)
from core import config  # noqa: E402, F401

# 2. Initialize shared Flask app, SQLAlchemy db, SocketIO, error handlers, CLI
from core.extensions import app, socketio  # noqa: E402
from flask import request  # noqa: E402
from services.payments import PAYMONGO_ENABLED  # noqa: E402
from core.startup import init_database  # noqa: E402

print(f"PAYMONGO_ENABLED = {PAYMONGO_ENABLED}")

# 3. Create database tables and seed default admin/config if missing
init_database(app)


# 4. Response headers (cache static assets, prevent caching on dynamic pages)
@app.after_request
def add_no_cache_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    # Allow browser caching for static assets (CSS, MP3 sounds)
    if request.endpoint == "static":
        return response
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


# 5. Register SocketIO handlers and all route modules (no Blueprints — preserves endpoints)
import core.sockets  # noqa: E402, F401
import routes.tickets  # noqa: E402, F401
import routes.customer  # noqa: E402, F401
import routes.admin  # noqa: E402, F401
import routes.queue_control  # noqa: E402, F401
import routes.accounts  # noqa: E402, F401
import routes.payments_routes  # noqa: E402, F401
import routes.display_api  # noqa: E402, F401


if __name__ == "__main__":
    try:
        lan_ip = socket.gethostbyname(socket.gethostname())
        print(f"Local Development: http://{lan_ip}:5001")
    except Exception:
        pass

    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    print(f"Server Starting... (debug={debug_mode})")
    socketio.run(app, debug=debug_mode, host='0.0.0.0', port=5001, allow_unsafe_werkzeug=True)
