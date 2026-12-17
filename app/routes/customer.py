from datetime import datetime
from flask import render_template, request, redirect, url_for, session

from services.browser_lock import _get_lock
from core.extensions import app, socketio
from database.models import db, QueueTicket, TicketAcknowledgement
from services.services import fetch_waiting_queue, fetch_active_service, retrieve_config_value


# ========================================
# Customer-Facing Routes
# ========================================

@app.route("/student/dashboard", methods=["GET"])
def customer_portal():
    """Customer dashboard displaying ticket status"""
    if not session.get("user_id"):
        tid = _get_lock()
        if tid:
            tk = QueueTicket.query.filter(
                QueueTicket.id == tid,
                QueueTicket.ticket_status.in_(["waiting", "serving"])
            ).first()
            if tk:
                session["user_id"] = tk.customer_ref_id
                return redirect(url_for("customer_portal"))

    notification = session.pop("ticket_message", "")
    active_ticket_id = None

    customer_id = session.get("user_id")
    if customer_id:
        pending_ticket = QueueTicket.query.filter(
            QueueTicket.customer_ref_id == customer_id,
            QueueTicket.ticket_status.in_(['waiting', 'serving'])
        ).first()
        if pending_ticket:
            active_ticket_id = pending_ticket.id

    if active_ticket_id is None:
        tid = _get_lock()
        if tid:
            tk = QueueTicket.query.filter(
                QueueTicket.id == tid,
                QueueTicket.ticket_status.in_(["waiting", "serving"])
            ).first()
            if tk:
                active_ticket_id = tk.id

    current_queue = fetch_waiting_queue()

    active_service = fetch_active_service()
    if active_service:
        current_queue.insert(0, active_service)

    resume_time = retrieve_config_value('resume_time_display', '')

    return render_template("customers.html",
                           message=notification,
                           ticket_id=active_ticket_id,
                           queue=current_queue,
                           resume_time=resume_time)


@app.route("/ack_ticket", methods=["POST"])
def ack_ticket_notification():
    """Records a customer acknowledging their call/recall notification and notifies admin."""
    customer_id = session.get("user_id")
    ticket_id = request.form.get("ticket_id", type=int)
    info = (request.form.get("info") or "").strip()

    if not customer_id or not ticket_id:
        return {"status": "error", "message": "Missing ID"}, 400

    if info not in ("INITIAL_CALL_ACK", "RECALL_ACK"):
        return {"status": "error", "message": "Invalid acknowledgment type"}, 400

    ticket = QueueTicket.query.filter_by(
        id=ticket_id,
        customer_ref_id=customer_id,
        ticket_status="serving",
    ).first()
    if not ticket:
        return {"status": "error", "message": "Ticket not found or not currently being served"}, 403

    try:
        new_ack = TicketAcknowledgement(
            ticket_id=ticket.id,
            customer_id=customer_id,
            info=info
        )
        db.session.add(new_ack)
        db.session.commit()

        student_name = ticket.customer_ref.fullname if ticket.customer_ref else "Unknown Student"

        socketio.emit('ack_log', {
            'ticket': ticket.id,
            'name': student_name,
            'info': info,
            'time': datetime.utcnow().strftime('%H:%M:%S')
        })

        return {"status": "success"}, 200
    except Exception as e:
        db.session.rollback()
        print(f"Error recording ACK: {e}")
        return {"status": "error", "message": "Internal server error"}, 500
