from datetime import datetime
from flask import request, redirect, url_for, flash

from core.extensions import app, socketio
from database.models import db, QueueTicket
from services.services import (
    push_queue_update,
    retrieve_config_value,
    update_config_value,
    require_admin_access,
)


# ========================================
# Admin Queue Control Routes
# ========================================

@app.route("/admin/serve_next", methods=["POST"])
@require_admin_access
def advance_to_next_customer():
    try:
        # Check Flow Status
        flow_status = retrieve_config_value('queue_flow_status', 'active')

        current_service = QueueTicket.query.filter_by(ticket_status='serving').order_by(QueueTicket.issue_time).first()
        next_waiting = QueueTicket.query.filter_by(ticket_status='waiting').order_by(QueueTicket.issue_time).first()

        # --- SCENARIO 1: PAUSED MODE (Break Mode) ---
        # Just finish the current person. Do NOT call the next.
        if flow_status == 'paused':
            if current_service:
                current_service.ticket_status = 'served'
                current_service.completion_time = datetime.utcnow()
                db.session.commit()

                # Notify the person leaving
                socketio.emit("force_logout", {"message": "Your service is complete. Thank you!"}, room=str(current_service.customer_ref_id))
                socketio.emit("announcement", {"message": f"Served: #{current_service.id} — Service Paused."})

                flash(f"Finished #{current_service.id}. Queue is PAUSED.", "warning")
            else:
                flash("Queue is paused and nobody is currently serving.", "info")

            push_queue_update(socketio)
            return redirect(url_for("admin_control_panel"))

        # --- SCENARIO 2: ACTIVE MODE (Normal Flow) ---
        # (This is your existing logic)
        if current_service and next_waiting:
            # Finish Current
            current_service.ticket_status = 'served'
            current_service.completion_time = datetime.utcnow()
            # Start Next
            next_waiting.ticket_status = 'serving'
            db.session.commit()

            # Notifications...
            socketio.emit("force_logout", {"message": "Service complete."}, room=str(current_service.customer_ref_id))
            socketio.emit("ticket_status", {"message": f"Ticket #{next_waiting.id} — It's your turn!"}, room=str(next_waiting.customer_ref_id))
            socketio.emit("announcement", {"message": f"Now serving: #{next_waiting.id} — {next_waiting.customer_ref.fullname}"})

            flash(f"Served #{current_service.id} → Now serving #{next_waiting.id}.", "success")

        elif current_service and not next_waiting:
            # Finish current, no one else waiting
            current_service.ticket_status = 'served'
            current_service.completion_time = datetime.utcnow()
            db.session.commit()
            socketio.emit("force_logout", {"message": "Service complete."}, room=str(current_service.customer_ref_id))
            flash(f"Ticket #{current_service.id} served. Queue empty.", "info")

        elif not current_service and next_waiting:
            # Nobody was serving, start the first person
            next_waiting.ticket_status = 'serving'
            db.session.commit()
            socketio.emit("ticket_status", {"message": f"Ticket #{next_waiting.id} — It's your turn!"}, room=str(next_waiting.customer_ref_id))
            socketio.emit("announcement", {"message": f"Now serving: #{next_waiting.id}"})
            flash(f"Now serving: Ticket #{next_waiting.id}", "success")

        push_queue_update(socketio)
        return redirect(url_for("admin_control_panel"))

    except Exception as error:
        db.session.rollback()
        print(f"Error: {error}")
        flash("Error occurred while advancing queue.", "danger")
        return redirect(url_for("admin_control_panel"))


@app.route("/admin/no_show_next", methods=["POST"])
@require_admin_access
def mark_customer_absent():
    """Mark ONLY the CURRENT serving customer as no-show"""
    try:
        # STRICT: Only look for the person currently being served
        target_ticket = QueueTicket.query.filter_by(ticket_status='serving').first()

        if not target_ticket:
            # If nobody is being served, stop immediately.
            flash("You must START SERVING a ticket before marking them as No-Show.", "warning")
            return redirect(url_for("admin_control_panel"))

        # Proceed to mark as no-show
        ticket_id = target_ticket.id
        target_ticket.ticket_status = 'no_show'
        target_ticket.completion_time = datetime.utcnow()
        db.session.commit()

        # Notify customer
        socketio.emit(
            "force_logout",
            {"message": "You have been marked absent. Please contact office if needed."},
            room=str(target_ticket.customer_ref_id)
        )

        # Notify Admin & Screen
        flash(f"Ticket #{ticket_id} marked as No-Show.", "warning")
        socketio.emit("announcement", {"message": f"Ticket #{ticket_id} marked as No-Show."})

        push_queue_update(socketio)
        return redirect(url_for("admin_control_panel"))

    except Exception as error:
        db.session.rollback()
        print(f"No-show marking failed: {error}")
        flash("Error occurred while marking no-show.", "danger")
        return redirect(url_for("admin_control_panel"))


@app.route("/admin/recall", methods=["POST"])
@require_admin_access
def recall_current_customer():
    """Re-broadcasts the call for the current customer with a 3x limit."""
    try:
        current_service = QueueTicket.query.filter_by(ticket_status='serving').first()

        if current_service:
            if current_service.recall_count >= 3:
                flash(f"Max recall limit reached (3/3) for Ticket #{current_service.id}.", "warning")
                return redirect(url_for("admin_control_panel"))

            current_service.recall_count += 1
            db.session.commit()

            socketio.emit(
                "ticket_status",
                {"message": f"RECALL ({current_service.recall_count}/3): Ticket #{current_service.id}, please proceed to the counter!"},
                room=str(current_service.customer_ref_id)
            )

            socketio.emit(
                "announcement",
                {"message": f"Calling again: Ticket #{current_service.id} — {current_service.customer_ref.fullname}"}
            )

            push_queue_update(socketio)

            flash(f"Recalled Ticket #{current_service.id} ({current_service.recall_count}/3).", "info")
        else:
            flash("No active ticket to recall.", "warning")

        return redirect(url_for("admin_control_panel"))

    except Exception as e:
        db.session.rollback()
        print(f"Recall error: {e}")
        flash("Error sending recall notification.", "danger")
        return redirect(url_for("admin_control_panel"))


@app.route("/admin/toggle_flow", methods=["POST"])
@require_admin_access
def toggle_queue_flow():
    try:
        current_status = retrieve_config_value('queue_flow_status', 'active')
        new_status = 'paused' if current_status == 'active' else 'active'
        update_config_value('queue_flow_status', new_status)

        socketio.emit('flow_status_update', {'status': new_status})

        return {"status": "success", "new_state": new_status}, 200
    except Exception as e:
        print(f"Toggle flow error: {e}")
        return {"status": "error", "message": "Internal server error"}, 500


@app.route("/admin/announce_resume", methods=["POST"])
@require_admin_access
def announce_resume():
    try:
        action = request.form.get("action", "post")
        resume_time = request.form.get("resume_time", "").strip()

        if action == "clear" or not resume_time:
            update_config_value('resume_time_display', '')
            socketio.emit('break_announcement', {'active': False})
            flash("Announcement banner cleared.", "info")
        else:
            update_config_value('resume_time_display', resume_time)
            socketio.emit('break_announcement', {'active': True, 'time': resume_time})
            flash(f"Banner Posted: Resuming at {resume_time}", "success")

        return redirect(url_for("admin_control_panel"))

    except Exception as e:
        print(f"Announcement error: {e}")
        flash("Error setting announcement.", "danger")
        return redirect(url_for("admin_control_panel"))
