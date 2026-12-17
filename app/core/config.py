import io
import os
import secrets
import sys
from dotenv import load_dotenv

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT_DIR = os.path.dirname(APP_DIR)

# Load .env before any module reads environment variables (e.g. payments.py)
load_dotenv(os.path.join(ROOT_DIR, ".env"))
load_dotenv(os.path.join(APP_DIR, ".env"))


def configure_app(app):
    """Apply Flask, session, and SQLAlchemy settings to the app instance."""
    _env_secret = os.environ.get("SECRET_KEY")
    if not _env_secret:
        _env_secret = secrets.token_hex(32)
        print("SECRET_KEY not set in environment - using a random one for "
              "this process only. Set SECRET_KEY before deploying, or every "
              "restart will log everyone out.")

    app.config['SECRET_KEY'] = _env_secret
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['SESSION_COOKIE_SECURE'] = os.environ.get("FLASK_ENV") == "production"
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{os.path.join(APP_DIR, "database", "queue.db")}'
    app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
        "connect_args": {"check_same_thread": False, "timeout": 15},
    }
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

    if hasattr(sys.stdout, "buffer") and not getattr(sys.stdout, "closed", False):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    if hasattr(sys.stderr, "buffer") and not getattr(sys.stderr, "closed", False):
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
