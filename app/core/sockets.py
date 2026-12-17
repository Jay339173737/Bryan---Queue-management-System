from flask import session
from flask_socketio import join_room

from core.extensions import socketio


# ========================================
# Real-time Communication Handlers
# ========================================

@socketio.on("join")
def handle_customer_join(data):
    """Process customer joining their notification room.

    The room id MUST come from the server-side session, never from the
    client payload - otherwise anyone can pass another customer's id and
    silently receive their "your turn"/ recall notifications.
    """
    customer_id = session.get("user_id")
    if customer_id is not None:
        notification_room = str(customer_id)
        join_room(notification_room)
        print(f"Customer ID {notification_room} connected to notification system")
