import os

from database.models import db, AdminUser, SystemConfig


def init_database(app):
    """Create tables and seed default admin and system config if missing."""
    with app.app_context():
        db.create_all()
        # Check if admin exists, if not create default
        if not AdminUser.query.filter_by(username="admin").first():
            _default_admin = AdminUser(username="admin", role="admin")
            _default_admin.set_password(os.environ.get("ADMIN_DEFAULT_PASSWORD", "admin123"))
            db.session.add(_default_admin)
            db.session.commit()
            print("Default admin created on startup - CHANGE THIS PASSWORD "
                  "before deploying (set ADMIN_DEFAULT_PASSWORD or create a "
                  "new admin with 'flask create_admin').")
        # Check if config exists
        if not SystemConfig.query.filter_by(config_key="daily_ticket_limit").first():
            db.session.add(SystemConfig(config_key="daily_ticket_limit", config_value="300"))
            db.session.commit()
