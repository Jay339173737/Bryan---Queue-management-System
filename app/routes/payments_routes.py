import uuid
from datetime import datetime
from flask import render_template, request, redirect, url_for, flash, session, make_response, jsonify

from services.browser_lock import _set_lock
from core.extensions import app, socketio
from database.models import db, QueueCustomer, QueueTicket, AdvancePayment
from services.payments import (
    create_checkout_session,
    fetch_checkout_payment_status,
    verify_webhook,
    PAYMONGO_ENABLED,
    ALLOW_DEMO_PAYMENTS,
    SERVICE_FEE_CENTAVOS,
)
from services.services import (
    check_ticket_limit,
    push_queue_update,
    price_for_document,
    DOCUMENT_PRICES,
    DOCUMENT_LABELS,
)


# ========================================
# Payment & Advance Batch Routes
# ========================================

@app.route("/account/pay-advance", methods=["GET", "POST"])
def pay_advance():
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if not session.get("authenticated"):
        if is_ajax:
            return jsonify(message="Please log in to pay in advance."), 401
        flash("Please log in to pay in advance.", "warning")
        return redirect(url_for("account_login"))

    if request.method == "POST":
        selected_documents = request.form.getlist("document_names")
        if not selected_documents:
            if is_ajax:
                return jsonify(message="Please select at least one service."), 400
            flash("Please select at least one service.", "warning")
            return redirect(url_for("pay_advance"))

        # Server-side price lookup — client totals are never trusted
        priced_documents = []
        for doc_name in selected_documents:
            price = price_for_document(doc_name)
            if price is None:
                if is_ajax:
                    return jsonify(message=f"'{doc_name}' is not a recognized document."), 400
                flash(f"'{doc_name}' is not a recognized document.", "danger")
                return redirect(url_for("pay_advance"))
            priced_documents.append((doc_name, price))

        if not PAYMONGO_ENABLED and not ALLOW_DEMO_PAYMENTS:
            if is_ajax:
                return jsonify(message="Online payment gateway is currently unavailable."), 503
            flash("Online payment gateway is currently unavailable.", "warning")
            return redirect(url_for("pay_advance"))

        batch_id = str(uuid.uuid4())
        line_items = [{"name": DOCUMENT_LABELS.get(n, n),
                       "amount": p * 100 + SERVICE_FEE_CENTAVOS,
                       "quantity": 1} for n, p in priced_documents]

        checkout = None
        if PAYMONGO_ENABLED:
            try:
                checkout = create_checkout_session(
                    line_items=line_items,
                    batch_id=batch_id,
                    description="QFlow advance payment",
                    success_url=url_for("payment_return", batch_id=batch_id,
                                        _external=True, kind="advance"),
                    cancel_url=url_for("pay_advance", _external=True),
                )
            except RuntimeError as e:
                print(f"PayMongo checkout failed: {e}")
                if is_ajax:
                    return jsonify(message="Payment gateway is unavailable. Please try again."), 502
                flash("Payment gateway is unavailable. Please try again.", "danger")
                return redirect(url_for("pay_advance"))

        # Create records as PENDING — flipped to "paid" only by the webhook
        for doc_name, price in priced_documents:
            db.session.add(AdvancePayment(
                customer_id=session["user_id"],
                document_name=doc_name,
                price=price,
                payment_status="pending" if PAYMONGO_ENABLED else "paid",
                payment_batch_id=batch_id,
                paymongo_checkout_id=checkout["checkout_id"] if checkout else None,
                paymongo_payment_intent=checkout["payment_intent_id"] if checkout else None,
                flow_kind="advance",
            ))
        db.session.commit()

        if checkout:
            if is_ajax:
                return jsonify(checkout_url=checkout["checkout_url"]), 200
            return redirect(checkout["checkout_url"])

        flash("Payment recorded (demo mode).", "success")
        return redirect(url_for("account_dashboard"))

    return render_template("pay_advance.html", prices=DOCUMENT_PRICES, labels=DOCUMENT_LABELS)


@app.route("/account/activate-batch/<batch_id>", methods=["POST"])
def activate_payment(batch_id):
    if not session.get("authenticated"):
        flash("Please log in.", "warning")
        return redirect(url_for("account_login"))

    customer = QueueCustomer.query.get(session["user_id"])
    if not customer:
        session.clear()
        flash("Account error. Please log in again.", "danger")
        return redirect(url_for("account_login"))

    if check_ticket_limit():
        flash("Today's ticket quota has been reached. Your paid services are safe — please activate tomorrow.", "warning")
        return redirect(url_for("account_dashboard"))

    existing_ticket = (QueueTicket.query
                       .filter(QueueTicket.customer_ref_id == customer.id,
                               QueueTicket.ticket_status.in_(["waiting", "serving"]))
                       .first())
    if existing_ticket:
        flash(f"You already have an active ticket (#{existing_ticket.id}). Please wait for it to be served before activating another.", "warning")
        return redirect(url_for("customer_portal"))

    batch_rows = AdvancePayment.query.filter_by(
        payment_batch_id=batch_id,
        customer_id=customer.id,
        is_used=False,
        flow_kind="advance",
    ).all()

    if not batch_rows:
        flash("Payment batch not found or already used.", "danger")
        return redirect(url_for("account_dashboard"))

    if any(row.payment_status != "paid" for row in batch_rows):
        flash("Payment not confirmed yet. Please complete checkout first.", "warning")
        return redirect(url_for("account_dashboard"))

    document_names = [row.document_name for row in batch_rows]
    combined_reason = ", ".join(document_names)
    total_amount = sum(row.price or 0 for row in batch_rows)

    # Atomic conditional update + ticket creation in a single transaction
    updated = AdvancePayment.query.filter_by(
        payment_batch_id=batch_id,
        customer_id=customer.id,
        is_used=False,
        payment_status="paid",
        flow_kind="advance",
    ).update({"is_used": True, "used_at": datetime.utcnow()})

    if updated != len(batch_rows):
        db.session.rollback()
        flash("This payment batch was already activated.", "warning")
        return redirect(url_for("account_dashboard"))

    new_ticket = QueueTicket(
        visit_reason=combined_reason,
        customer_ref_id=customer.id,
        payment_method="advance",
        payment_status="paid",
        amount_due=total_amount,
    )
    db.session.add(new_ticket)
    db.session.commit()

    session["ticket_message"] = f"Ticket #{new_ticket.id} issued for: {combined_reason}"
    session["user_id"] = customer.id
    resp = make_response(redirect(url_for("customer_portal")))
    _set_lock(resp, new_ticket.id)
    push_queue_update(socketio)
    return resp


@app.route("/paymongo/webhook", methods=["POST"])
def paymongo_webhook():
    raw = request.get_data()
    if not verify_webhook(raw, request.headers.get("Paymongo-Signature", "")):
        return {"error": "invalid signature"}, 400

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return {"error": "invalid json"}, 400

    event = body.get("data") or {}
    event_attrs = event.get("attributes") or {}
    event_type = event_attrs.get("type", "")

    if event_type == "checkout_session.payment.paid":
        sess = event_attrs.get("data") or {}
        sess_attrs = sess.get("attributes") or {}
        metadata = sess_attrs.get("metadata") or {}
        ref = sess_attrs.get("reference_number") or metadata.get("batch_id")
        if ref:
            rows = AdvancePayment.query.filter_by(
                payment_batch_id=ref,
                payment_status="pending",
            ).all()
            for row in rows:
                row.payment_status = "paid"
            if rows:
                db.session.commit()
                print(f"PayMongo paid: batch {ref} ({len(rows)} row(s))")
    return {"received": True}, 200


def _sync_pending_batch_with_paymongo(rows):
    """Fallback check directly against PayMongo if webhook hasn't arrived yet."""
    if not rows or not PAYMONGO_ENABLED:
        return
    primary = rows[0]
    if primary.payment_status != "pending" or not primary.paymongo_checkout_id:
        return
    remote_status = fetch_checkout_payment_status(primary.paymongo_checkout_id)
    if remote_status in ("paid", "expired"):
        for r in rows:
            if r.payment_status == "pending":
                r.payment_status = remote_status
        db.session.commit()


@app.route("/payment/return")
def payment_return():
    if not session.get("authenticated"):
        flash("Please log in to view your payment status.", "warning")
        return redirect(url_for("account_login"))

    batch_id = (request.args.get("batch_id") or "").strip()
    rows = AdvancePayment.query.filter_by(
        payment_batch_id=batch_id,
        customer_id=session["user_id"],
    ).all()
    if not rows:
        flash("Payment record not found.", "danger")
        return redirect(url_for("landing_page"))

    _sync_pending_batch_with_paymongo(rows)

    primary = rows[0]
    # Always trust the DB flow_kind, never the URL query parameter
    kind = primary.flow_kind or "advance"

    if primary.payment_status == "paid":
        return _finish_paid_flow(primary, kind)
    if primary.payment_status in ("failed", "expired"):
        flash("Payment was not completed. You have not been charged.", "warning")
        return redirect(url_for("pay_advance") if kind == "advance"
                        else url_for("landing_page"))

    # Still pending → webhook hasn't arrived yet → show combined batch summary
    total_amount = sum(r.price or 0 for r in rows)
    combined_label = ", ".join(DOCUMENT_LABELS.get(r.document_name, r.document_name) for r in rows)
    return render_template("payment_processing.html",
                           batch_id=batch_id, kind=kind,
                           amount=total_amount,
                           label=combined_label)


@app.route("/payment/status/<batch_id>")
def payment_status(batch_id):
    if not session.get("authenticated"):
        return {"status": "unauthorized"}, 401

    rows = AdvancePayment.query.filter_by(
        payment_batch_id=batch_id,
        customer_id=session["user_id"],
    ).all()
    if not rows:
        return {"status": "unknown"}, 404
    _sync_pending_batch_with_paymongo(rows)
    return {"status": rows[0].payment_status}


def _finish_paid_flow(row, kind):
    """Called once payment is confirmed. Issues the ticket for 'ticket' flow."""
    if kind == "ticket":
        # Prevent replay / double-spend if already consumed
        if row.is_used:
            flash("This payment has already been used to issue a ticket.", "info")
            return redirect(url_for("customer_portal"))

        existing = QueueTicket.query.filter(
            QueueTicket.customer_ref_id == row.customer_id,
            QueueTicket.ticket_status.in_(["waiting", "serving"])).first()
        if existing:
            session["ticket_message"] = f"You already have an active ticket (#{existing.id})."
            return redirect(url_for("customer_portal"))

        if check_ticket_limit():
            flash("Payment confirmed, but today's ticket quota has been reached. Please contact the office.", "warning")
            return redirect(url_for("landing_page"))

        # Atomically mark payment used and issue ticket in one transaction
        updated = AdvancePayment.query.filter_by(
            id=row.id,
            is_used=False,
            payment_status="paid",
            flow_kind="ticket",
        ).update({"is_used": True, "used_at": datetime.utcnow()})

        if updated != 1:
            db.session.rollback()
            flash("This payment has already been used to issue a ticket.", "info")
            return redirect(url_for("customer_portal"))

        new_ticket = QueueTicket(
            visit_reason=row.document_name,
            customer_ref_id=row.customer_id,
            payment_method="online",
            payment_status="paid",
            amount_due=row.price,
        )
        db.session.add(new_ticket)
        db.session.commit()
        session["user_id"] = row.customer_id
        session["ticket_message"] = f"Payment confirmed! Ticket #{new_ticket.id} issued."
        resp = make_response(redirect(url_for("customer_portal")))
        _set_lock(resp, new_ticket.id)
        push_queue_update(socketio)
        return resp

    # advance flow → back to dashboard with the paid batch ready to activate
    flash("Payment confirmed! Your service is ready to activate.", "success")
    return redirect(url_for("account_dashboard"))
