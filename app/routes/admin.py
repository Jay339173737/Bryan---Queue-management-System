from flask import render_template, request, redirect, url_for, flash, session
from sqlalchemy.orm import joinedload

from core.extensions import app
from database.models import db, AdminUser, QueueTicket
from services.services import (
    fetch_waiting_queue,
    fetch_active_service,
    count_todays_tickets,
    retrieve_config_value,
    update_config_value,
    require_admin_access,
    is_login_locked,
    record_failed_login,
    clear_failed_logins,
)


# ========================================
# Admin-Facing Routes
# ========================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    """Administrator authentication endpoint (manual validation)"""
    if request.method == "POST":
        entered_username = (request.form.get("username") or "").strip()
        entered_password = (request.form.get("password") or "").strip()

        if not entered_username or not entered_password:
            flash("Please enter username and password.", "warning")
            return redirect(url_for("admin_login"))

        # Throttle by IP + username so a script can't brute-force the
        # password with unlimited attempts.
        lock_key = f"{request.remote_addr}:{entered_username.lower()}"
        if is_login_locked(lock_key):
            flash(f"Too many failed attempts. Please wait a few minutes and try again.", "danger")
            return redirect(url_for("admin_login"))

        admin_account = AdminUser.query.filter_by(username=entered_username, role='admin').first()
        if admin_account and admin_account.verify_password(entered_password):
            clear_failed_logins(lock_key)
            session.clear()
            session["username"] = admin_account.username
            session["role"] = admin_account.role
            flash("Authentication successful. Welcome to admin panel.", "success")
            return redirect(url_for("admin_control_panel"))

        record_failed_login(lock_key)
        flash("Authentication failed. Please verify your credentials.", "danger")
        return redirect(url_for("admin_login"))

    return render_template("admin_login.html")


@app.route("/admin/dashboard", methods=["GET", "POST"])
@require_admin_access
def admin_control_panel():
    """Main administrative control panel"""
    if request.method == "POST":
        updated_limit = (request.form.get("daily_limit") or "").strip()
        if updated_limit.isdigit() and 1 <= int(updated_limit) <= 1000:
            try:
                update_config_value('daily_ticket_limit', int(updated_limit))
                flash("Daily ticket limit has been updated.", "success")
            except Exception:
                db.session.rollback()
                flash("Failed to update daily limit.", "danger")
        else:
            flash("Daily limit must be a whole number between 1 and 1000.", "warning")
        return redirect(url_for("admin_control_panel"))

    flow_status = retrieve_config_value('queue_flow_status', 'active')

    resume_time_display = retrieve_config_value('resume_time_display', '')

    tickets_today = count_todays_tickets()
    max_daily_tickets = int(retrieve_config_value('daily_ticket_limit', 300))

    pending_queue = fetch_waiting_queue()
    queue_length = len(pending_queue)

    currently_serving = fetch_active_service()
    next_in_line = pending_queue[0] if pending_queue else None
    queue_active = bool(currently_serving or pending_queue)

    return render_template(
        "admin.html",
        queue=pending_queue,
        total_in_queue=queue_length,
        today_count=tickets_today,
        daily_limit=max_daily_tickets,
        current_ticket=currently_serving,
        next_ticket=next_in_line,
        has_queue=queue_active,
        flow_status=flow_status,
        resume_time=resume_time_display  # Pass to template
    )


@app.route("/admin/history")
@require_admin_access
def view_ticket_history():
    """Display historical ticket records (capped at 200 most recent per tab)."""
    completed_tickets = (QueueTicket.query
                         .options(joinedload(QueueTicket.customer_ref))
                         .filter_by(ticket_status='served')
                         .order_by(QueueTicket.completion_time.desc())
                         .limit(200)
                         .all())
    absent_tickets = (QueueTicket.query
                      .options(joinedload(QueueTicket.customer_ref))
                      .filter_by(ticket_status='no_show')
                      .order_by(QueueTicket.completion_time.desc())
                      .limit(200)
                      .all())

    completed_list = [ticket.serialize() for ticket in completed_tickets]
    absent_list = [ticket.serialize() for ticket in absent_tickets]

    return render_template("history.html", served=completed_list, no_show=absent_list)


@app.route("/admin/logout")
def admin_logout():
    """Terminate administrative session"""
    session.clear()
    flash("You have been logged out successfully.", "info")
    return redirect(url_for("admin_login"))
