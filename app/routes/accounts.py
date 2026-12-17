from flask import render_template, request, redirect, url_for, flash, session, make_response, jsonify

from services.browser_lock import _clear_lock
from core.extensions import app
from database.models import db, QueueCustomer, AdvancePayment
from services.services import is_login_locked, record_failed_login, clear_failed_logins


# ========================================
# Customer Account Routes
# ========================================

@app.route("/account/login", methods=["GET", "POST"])
def account_login():
    if request.method == "POST":
        student_number = (request.form.get("student_id") or "").strip()
        password = request.form.get("password") or ""

        lock_key = f"acct:{request.remote_addr}:{student_number.lower()}"
        if is_login_locked(lock_key):
            flash("Too many failed login attempts. Please wait a few minutes and try again.", "danger")
            return redirect(url_for("account_login"))

        customer = QueueCustomer.query.filter_by(student_number=student_number).first()
        if not customer or not customer.verify_password(password):
            record_failed_login(lock_key)
            flash("Invalid student number or password.", "danger")
            return redirect(url_for("account_login"))

        clear_failed_logins(lock_key)
        session.clear()
        session["user_id"] = customer.id
        session["authenticated"] = True
        flash(f"Welcome back, {customer.get_display_name()}!", "success")
        resp = make_response(redirect(url_for("landing_page")))
        _clear_lock(resp)
        return resp

    return render_template("account_login.html")


@app.route("/account/signup", methods=["GET", "POST"])
def account_signup():
    if request.method == "POST":
        student_number = (request.form.get("student_id") or "").strip()
        given_name = (request.form.get("first_name") or "").strip()
        family_name = (request.form.get("last_name") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if not student_number or not given_name or not family_name or not password:
            flash("Student number, first name, last name, and password are required.", "warning")
            return redirect(url_for("account_signup"))

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return redirect(url_for("account_signup"))

        if len(password) < 6:
            flash("Password must be at least 6 characters.", "warning")
            return redirect(url_for("account_signup"))

        existing = QueueCustomer.query.filter_by(student_number=student_number).first()
        if existing and existing.password_hash:
            flash("An account already exists for that student number. Please log in.", "warning")
            return redirect(url_for("account_login"))

        if existing and (existing.firstname or existing.lastname):
            on_file_first = (existing.firstname or "").strip().lower()
            on_file_last = (existing.lastname or "").strip().lower()
            if on_file_first != given_name.strip().lower() or on_file_last != family_name.strip().lower():
                flash("That student number already has records under a different name. "
                      "Please visit the office to verify your identity.", "danger")
                return redirect(url_for("account_signup"))

        customer = existing or QueueCustomer(
            customer_type="student",
            student_number=student_number,
        )
        customer.firstname = given_name
        customer.lastname = family_name
        customer.fullname = f"{given_name} {family_name}".strip()
        customer.set_password(password)

        if not existing:
            db.session.add(customer)
        db.session.commit()

        session.clear()
        session["user_id"] = customer.id
        session["authenticated"] = True
        flash("Account created successfully.", "success")
        resp = make_response(redirect(url_for("landing_page")))
        _clear_lock(resp)
        return resp

    return render_template("account_signup.html")


@app.route("/account/logout")
def account_logout():
    session.pop("authenticated", None)
    session.pop("user_id", None)
    resp = make_response(redirect(url_for("landing_page")))
    _clear_lock(resp)
    return resp


@app.route("/account/dashboard")
def account_dashboard():
    if not session.get("authenticated"):
        flash("Please log in.", "warning")
        return redirect(url_for("account_login"))

    unused_rows = AdvancePayment.query.filter_by(
        customer_id=session["user_id"],
        is_used=False,
        payment_status="paid",
        flow_kind="advance",
    ).order_by(AdvancePayment.created_at.desc()).all()

    batches = {}
    for row in unused_rows:
        if row.payment_batch_id not in batches:
            batches[row.payment_batch_id] = {
                "batch_id": row.payment_batch_id,
                "documents": [],
                "created_at": row.created_at,
            }
        batches[row.payment_batch_id]["documents"].append(row.document_name)

    payment_batches = list(batches.values())

    return render_template("account_dashboard.html", payment_batches=payment_batches)


@app.route("/account/edit-name", methods=["GET", "POST"])
def edit_name():
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if not session.get("authenticated"):
        if is_ajax:
            return jsonify(success=False, message="Not logged in."), 401
        flash("Please log in.", "warning")
        return redirect(url_for("account_login"))

    customer = QueueCustomer.query.get(session["user_id"])
    if not customer:
        session.clear()
        if is_ajax:
            return jsonify(success=False, message="Account not found."), 401
        flash("Account not found. Please log in again.", "danger")
        return redirect(url_for("account_login"))

    if request.method == "POST":
        given_name = (request.form.get("first_name") or "").strip()
        family_name = (request.form.get("last_name") or "").strip()

        if not given_name or not family_name:
            if is_ajax:
                return jsonify(success=False, message="Both first and last name are required.")
            flash("Both first and last name are required.", "warning")
            return redirect(url_for("edit_name"))

        customer.firstname = given_name
        customer.lastname = family_name
        customer.fullname = f"{given_name} {family_name}"
        db.session.commit()

        if is_ajax:
            return jsonify(success=True, full_name=customer.get_display_name())

        flash("Name updated successfully.", "success")
        return redirect(url_for("landing_page"))

    return redirect(url_for("landing_page"))
