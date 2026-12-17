import os
from core import config  # noqa: F401 - ensures .env is loaded before other modules

from flask import Flask
from flask_socketio import SocketIO

from core.cli import register_cli_commands
from core.error_handlers import register_error_handlers
from database.models import db

app = Flask(
    __name__,
    template_folder=os.path.join(config.APP_DIR, "templates"),
    static_folder=os.path.join(config.APP_DIR, "static"),
)
config.configure_app(app)

db.init_app(app)
socketio = SocketIO(app, cors_allowed_origins="*")
register_error_handlers(app)
register_cli_commands(app)
