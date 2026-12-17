import os
import secrets
from flask import request, jsonify

from core.extensions import app
from database.models import QueueTicket
from services.services import retrieve_config_value


# ========================================
# ESP32 Hardware Display API
# ========================================

@app.route("/api/display")
def api_display():
    expected = os.environ.get("DEVICE_API_KEY", "")
    given = request.headers.get("X-Device-Key", "")
    if not expected or not secrets.compare_digest(given, expected):
        return jsonify(error="unauthorized"), 401

    current = (QueueTicket.query.filter_by(ticket_status='serving')
               .order_by(QueueTicket.issue_time).first())
    waiting_q = QueueTicket.query.filter_by(ticket_status='waiting')
    upcoming = [t.id for t in waiting_q.order_by(QueueTicket.issue_time).limit(3).all()]
    return jsonify(
        serving=current.id if current else None,
        recall=current.recall_count if current else 0,
        waiting=waiting_q.count(),
        next=upcoming,
        paused=(retrieve_config_value('queue_flow_status', 'active') == 'paused'),
    )
