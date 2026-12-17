import uuid
from flask import render_template, request, redirect, url_for, flash, session, make_response, jsonify
from markupsafe import Markup
from sqlalchemy.exc import IntegrityError

from services.browser_lock import _get_lock, _set_lock
from core.extensions import app, socketio
from database.models import db, QueueCustomer, QueueTicket, AdvancePayment
from services.payments import create_checkout_session, PAYMONGO_ENABLED, ALLOW_DEMO_PAYMENTS
from services.services import (
    check_ticket_limit,
    verify_duplicate_ticket,
    retrieve_or_create_customer,
    push_queue_update,
    retrieve_config_value,
    price_for_document,
    DOCUMENT_PRICES,
    DOCUMENT_LABELS,
)


# ========================================
# Public-Facing Routes
# ========================================

@app.route("/")
def landing_page():
    tid = _get_lock()
    if tid:
        locked_ticket = QueueTicket.query.filter(
            QueueTicket.id == tid,
            QueueTicket.ticket_status.in_(['waiting', 'serving'])
        ).first()
        if locked_ticket:
            # Never let a stale browser lock cookie overwrite a different logged-in user
            if not session.get("authenticated") or locked_ticket.customer_ref_id == session.get("user_id"):
                session["user_id"] = locked_ticket.customer_ref_id
                return redirect(url_for("customer_portal"))

    # --- ADDED: Fetch resume time for landing page ---
    resume_time = retrieve_config_value('resume_time_display', '')

    session_customer_name = None
    session_customer_id = None
    session_customer_firstname = None
    session_customer_lastname = None
    if session.get("authenticated"):
        customer = QueueCustomer.query.get(session["user_id"])
        if customer:
            session_customer_name = customer.get_display_name()
            session_customer_id = customer.student_number
            session_customer_firstname = customer.firstname
            session_customer_lastname = customer.lastname

    return render_template("home.html", resume_time=resume_time,
                            session_customer_name=session_customer_name,
                            session_customer_id=session_customer_id,
                            session_customer_firstname=session_customer_firstname,
                            session_customer_lastname=session_customer_lastname,
                            prices=DOCUMENT_PRICES, labels=DOCUMENT_LABELS)


@app.route("/get_ticket", methods=["POST"])
def process_ticket_request():
    """
    Create a new queue ticket for a student or guest.
    Prevents duplicate tickets while one is already active.
    """
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    try:
        # ---------- identity: from account if logged in, else from form ----------
        if session.get("authenticated"):
            customer_record = QueueCustomer.query.get(session["user_id"])
            if not customer_record:
                if is_ajax:
                    return jsonify(message="Account error. Please log in again."), 401
                flash("Account error. Please log in again.", "danger")
                return redirect(url_for("account_login"))
            customer_type = "student"
            student_id = customer_record.student_number
            given_name = customer_record.firstname
            family_name = customer_record.lastname
        else:
            customer_type = request.form.get("user_type", "").strip().lower()
            student_id    = (request.form.get("student_id") or "").strip() or None
            given_name    = (request.form.get("first_name")  or "").strip() or None
            family_name   = (request.form.get("last_name")   or "").strip() or None

        bypass_warning = request.form.get("force", "false").lower() in ("1", "true", "yes")
        raw_reason = request.form.get("reason", "").strip()
        visit_purpose = raw_reason
        selected_docs = []
        reason_other = ""

        # ---------- basic validation ----------
        if customer_type not in ("student", "guest"):
            if is_ajax:
                return jsonify(message="Invalid customer type specified."), 400
            flash("Invalid customer type specified.", "danger")
            return redirect(url_for("landing_page"))

        # ---------- build final purpose ----------
        amount_due = 0
        if visit_purpose == "Document Request":
            docs = request.form.getlist("doc_list")          # list of check-boxes
            if not docs:
                if is_ajax:
                    return jsonify(message="Please select at least one document."), 400
                flash("Please select at least one document.", "warning")
                return redirect(url_for("landing_page"))

            # Never trust a price submitted by the client - look each
            # document up in the server-side catalog, same as pay_advance.
            for doc_name in docs:
                price = price_for_document(doc_name)
                if price is None:
                    if is_ajax:
                        return jsonify(message=f"'{doc_name}' is not a recognized document."), 400
                    flash(f"'{doc_name}' is not a recognized document.", "danger")
                    return redirect(url_for("landing_page"))
                amount_due += price

            selected_docs = list(docs)
            visit_purpose = "Documents - " + ", ".join(docs)

        elif visit_purpose in ("Other", "Other documents"):
            reason_other = request.form.get("reason_other", "").strip()
            visit_purpose = reason_other
            if not visit_purpose:
                if is_ajax:
                    return jsonify(message="Please provide a reason for your visit."), 400
                flash("Please provide a reason for your visit.", "warning")
                return redirect(url_for("landing_page"))

        # ---------- payment method ----------
        payment_method = (request.form.get("payment_method") or "cash").strip().lower()

        if payment_method not in ("cash", "online"):
            if is_ajax:
                return jsonify(message="Invalid payment method selected."), 400
            flash("Invalid payment method selected.", "danger")
            return redirect(url_for("landing_page"))

        if payment_method == "online":
            if not session.get("authenticated"):
                if is_ajax:
                    return jsonify(message="Online payment requires a free account. Please sign up or log in first."), 401
                signup_url = url_for("account_signup")
                msg = Markup(f'Online payment needs a free account. <a href="{signup_url}" style="color: inherit; text-decoration: underline; font-weight: bold;">Sign up here</a> — it only takes a minute!')
                flash(msg, "warning")
                return redirect(url_for("landing_page"))
            if amount_due <= 0:
                payment_method = "cash"
                payment_status = "paid"
            elif not PAYMONGO_ENABLED:
                if ALLOW_DEMO_PAYMENTS:
                    payment_status = "paid"
                else:
                    if is_ajax:
                        return jsonify(message="Online payment is currently unavailable. Please choose Cash at the counter."), 503
                    flash("Online payment is currently unavailable. Please choose Cash at the counter.", "warning")
                    return redirect(url_for("landing_page"))
            else:
                payment_status = "pending"
        else:
            payment_status = "unpaid"

        # ---------- block unauthenticated use of registered student IDs ----------
        if not session.get("authenticated") and customer_type == "student" and student_id:
            registered = QueueCustomer.query.filter_by(student_number=student_id).first()
            if registered and registered.password_hash:
                if is_ajax:
                    return jsonify(message="This Member ID has a registered account. Please log in first."), 401
                flash("This Member ID has a registered account. Please log in to get a ticket.", "warning")
                return redirect(url_for("account_login"))

        # ---------- duplicate-name warning (soft check) ----------
        if not bypass_warning and given_name and family_name and verify_duplicate_ticket(given_name, family_name):
            return render_template(
                "name_warning.html",
                first=given_name, last=family_name, sid=student_id,
                reason=raw_reason, reason_other=reason_other,
                doc_list=selected_docs, payment_method=payment_method,
                user_type=customer_type
            )

        # ---------- daily ticket limit ----------
        if check_ticket_limit():
            if is_ajax:
                return jsonify(message="Today's ticket quota has been reached. Please return tomorrow."), 429
            session["ticket_message"] = "Today's ticket quota has been reached. Please return tomorrow."
            return redirect(url_for("customer_portal"))

        # ---------- get or create customer (SKIP if already logged in) ----------
        if not session.get("authenticated"):
            try:
                customer_record = retrieve_or_create_customer(customer_type, student_id, given_name, family_name)
            except IntegrityError:
                flash("An account with that student number already exists. If this is an error, please contact the office.", "danger")
                return redirect(url_for("landing_page"))

            if not customer_record:
                flash("Unable to register or find customer record.", "danger")
                return redirect(url_for("landing_page"))

        existing_ticket = (QueueTicket.query
                           .filter(QueueTicket.customer_ref_id == customer_record.id,
                                   QueueTicket.ticket_status.in_(["waiting", "serving"]))
                           .first())

        ticket_to_lock = None
        if existing_ticket:
            if is_ajax:
                return jsonify(message=f"You already have an active ticket (#{existing_ticket.id})."), 409
            recover_url = url_for('recover_ticket')
            msg = Markup(f"You already have an active ticket (#{existing_ticket.id}). "
                         f"<a href='{recover_url}' style='color: inherit; text-decoration: underline; font-weight: bold;'>Click here to recover it.</a>")
            flash(msg, "warning")
            return redirect(url_for("landing_page"))

        else:
            if payment_method == "online" and PAYMONGO_ENABLED and amount_due > 0:
                batch_id = str(uuid.uuid4())
                try:
                    checkout = create_checkout_session(
                        line_items=[{"name": visit_purpose[:60],
                                     "amount": amount_due * 100,
                                     "quantity": 1}],
                        batch_id=batch_id,
                        description=f"QFlow ticket fee — {visit_purpose[:60]}",
                        success_url=url_for("payment_return", batch_id=batch_id,
                                            _external=True, kind="ticket"),
                        cancel_url=url_for("landing_page", _external=True),
                    )
                except RuntimeError as e:
                    print(f"PayMongo checkout failed: {e}")
                    if is_ajax:
                        return jsonify(message="Payment gateway is unavailable. Please try again or pay with Cash."), 502
                    flash("Payment gateway is unavailable. Please try again or pay with Cash.", "danger")
                    return redirect(url_for("landing_page"))

                db.session.add(AdvancePayment(
                    customer_id=customer_record.id,
                    document_name=visit_purpose[:200],
                    price=amount_due,
                    payment_status="pending",
                    payment_batch_id=batch_id,
                    paymongo_checkout_id=checkout["checkout_id"],
                    paymongo_payment_intent=checkout["payment_intent_id"],
                    flow_kind="ticket",
                ))
                db.session.commit()

                if is_ajax:
                    return jsonify(checkout_url=checkout["checkout_url"]), 200
                return redirect(checkout["checkout_url"])

            new_ticket = QueueTicket(
                visit_reason=visit_purpose,
                customer_ref_id=customer_record.id,
                payment_method=payment_method,
                payment_status=payment_status,
                amount_due=amount_due
            )
            db.session.add(new_ticket)

            try:
                # Flush first to generate the Ticket ID, then commit atomically
                db.session.flush()

                if customer_type == 'guest' and family_name:
                    clean_lastname = family_name.lower().replace(" ", "")
                    generated_id = f"#{new_ticket.id}{clean_lastname}"
                    customer_record.student_number = generated_id
                    session["ticket_message"] = (f"Ticket #{new_ticket.id} issued! "
                                                 f"Your Guest Recovery ID is: {generated_id}")
                else:
                    session["ticket_message"] = f"Ticket #{new_ticket.id} has been issued successfully!"

                db.session.commit()

            except IntegrityError:
                db.session.rollback()
                flash("Database error while issuing your ticket. Please try again.", "danger")
                return redirect(url_for("landing_page"))

            ticket_to_lock = new_ticket
            push_queue_update(socketio)

        # ---------- session + browser lock ----------
        session["user_id"] = customer_record.id
        resp = make_response(redirect(url_for("customer_portal")))
        _set_lock(resp, ticket_to_lock.id)
        return resp

    except Exception as error:
        db.session.rollback()
        print(f"Ticket request failed: {error}")
        import traceback
        traceback.print_exc()
        if is_ajax:
            return jsonify(message="System error occurred. Please try again."), 500
        flash("System error occurred. Please try again.", "danger")
        return redirect(url_for("landing_page"))


@app.route("/recover_ticket", methods=["GET", "POST"])
def recover_ticket():
    """
    Allows a user to re-login to their active ticket using their details.
    Updates the browser lock so they stay logged in.
    """
    if request.method == "POST":
        student_id  = (request.form.get("student_id") or "").strip()
        given_name  = (request.form.get("first_name") or "").strip()
        family_name = (request.form.get("last_name")  or "").strip()

        # Base query for active tickets (waiting or serving)
        query = (QueueTicket.query
                 .join(QueueCustomer)
                 .filter(QueueTicket.ticket_status.in_(['waiting', 'serving']))
                 .order_by(QueueTicket.issue_time.desc()))

        # Filter Logic:
        # If Student ID / Guest Recovery ID is provided, match case-insensitively + Names
        if student_id:
            latest_ticket = query.filter(
                QueueCustomer.student_number.ilike(student_id),
                QueueCustomer.firstname.ilike(given_name),
                QueueCustomer.lastname.ilike(family_name)
            ).first()
        # If NO Student ID (Guest), match Names only
        else:
            latest_ticket = query.filter(
                QueueCustomer.customer_type == 'guest',
                QueueCustomer.firstname.ilike(given_name),
                QueueCustomer.lastname.ilike(family_name)
            ).first()

        if latest_ticket:
            # 1. Restore Session (clear any previous authenticated account session)
            session.pop("authenticated", None)
            session["user_id"] = latest_ticket.customer_ref_id
            session["ticket_message"] = f"Ticket #{latest_ticket.id} recovered successfully!"

            # 2. Create Response & Restore Browser Lock (Critical Step)
            resp = make_response(redirect(url_for("customer_portal")))
            _set_lock(resp, latest_ticket.id)

            return resp

        flash("No active ticket found with those details.", "danger")
        return redirect(url_for("recover_ticket"))

    return render_template("recover_ticket.html")
