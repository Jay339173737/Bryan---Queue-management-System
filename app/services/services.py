"""
Business-logic layer for the queue system.
"""
from datetime import datetime, timedelta
from functools import wraps
from typing import Optional, List, Dict, Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from flask import session, flash, redirect, url_for
from flask_socketio import SocketIO

from database.models import db, QueueTicket, QueueCustomer, SystemConfig


# --------------------------------------------------
# Document prices (server-side source of truth)
# --------------------------------------------------
# Prices in whole pesos. NEVER trust a price submitted by the client -
# always look it up here. Keeping this in one place also means the
# PayMongo line-item amount (in centavos) comes from the same catalog.
DOCUMENT_PRICES: Dict[str, int] = {
    "COR": 50,
    "Diploma": 150,
    "Transcript of Records": 100,
    "Honorable Dismissal": 100,
    "CAV": 80,
    "Form 137": 50,
}

# Friendlier labels for the pay-advance page. Falls back to the raw key
# for anything not listed here.
DOCUMENT_LABELS: Dict[str, str] = {
    "COR": "Certificate of Registration (COR)",
    "CAV": "CAV (Authentication)",
}


def price_for_document(name: str) -> Optional[int]:
    """Return the trusted peso price for a known document, or None."""
    return DOCUMENT_PRICES.get(name)


# --------------------------------------------------
# Simple in-memory admin login throttle
# --------------------------------------------------
# Not distributed / not persistent across restarts - fine for a single
# small Flask process, but swap for a real store (e.g. Redis) if this
# ever runs behind multiple workers.
_failed_logins: Dict[str, List[datetime]] = {}
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_MINUTES = 10


def is_login_locked(key: str) -> bool:
    cutoff = datetime.utcnow() - timedelta(minutes=LOGIN_WINDOW_MINUTES)
    attempts = [t for t in _failed_logins.get(key, []) if t > cutoff]
    if attempts:
        _failed_logins[key] = attempts
    else:
        _failed_logins.pop(key, None)
    return len(attempts) >= LOGIN_MAX_ATTEMPTS


def record_failed_login(key: str) -> None:
    now = datetime.utcnow()
    # Prevent unbounded memory growth from random keys/IPs
    if len(_failed_logins) > 1000:
        cutoff = now - timedelta(minutes=LOGIN_WINDOW_MINUTES)
        stale_keys = [k for k, ts in _failed_logins.items() if not any(t > cutoff for t in ts)]
        for k in stale_keys:
            _failed_logins.pop(k, None)
    _failed_logins.setdefault(key, []).append(now)


def clear_failed_logins(key: str) -> None:
    _failed_logins.pop(key, None)


# --------------------------------------------------
# Queue helpers
# --------------------------------------------------

def fetch_waiting_queue() -> List[Dict[str, Any]]:
    pending = (QueueTicket.query
               .options(joinedload(QueueTicket.customer_ref))
               .filter(QueueTicket.ticket_status == 'waiting')
               .order_by(QueueTicket.issue_time)
               .all())

    return [t.serialize() for t in pending]


def fetch_active_service() -> Optional[Dict[str, Any]]:
    """Return serialised ticket currently being served."""
    active = (QueueTicket.query
              .options(joinedload(QueueTicket.customer_ref))
              .filter_by(ticket_status='serving')
              .order_by(QueueTicket.issue_time)
              .first())
    return active.serialize() if active else None


def count_todays_tickets() -> int:
    """How many tickets were issued today (UTC date, index-friendly range)."""
    start_of_day = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    end_of_day = start_of_day + timedelta(days=1)
    return (QueueTicket.query
            .filter(QueueTicket.issue_time >= start_of_day,
                    QueueTicket.issue_time < end_of_day)
            .count())


def check_ticket_limit() -> bool:
    """True if daily quota exceeded."""
    max_tickets = int(retrieve_config_value('daily_ticket_limit', 300))
    return count_todays_tickets() >= max_tickets


def verify_duplicate_ticket(fname: str, lname: str) -> bool:
    """True if customer fname+lname already has a waiting/serving ticket."""
    dup = (QueueTicket.query
           .join(QueueCustomer)
           .filter(QueueCustomer.firstname.ilike(fname.strip()),
                   QueueCustomer.lastname.ilike(lname.strip()),
                   QueueTicket.ticket_status.in_(['waiting', 'serving']))
           .first())
    return dup is not None


# --------------------------------------------------
# Customer CRUD
# --------------------------------------------------
def retrieve_or_create_customer(cust_type: str,
                                student_num: Optional[str] = None,
                                fname: Optional[str] = None,
                                lname: Optional[str] = None) -> QueueCustomer:
    """
    Find or create a QueueCustomer.
    Caller must commit the session after creating the ticket.
    """
    student_num = (student_num or "").strip() or None
    fname = (fname or "").strip() or None
    lname = (lname or "").strip() or None

    display = f"{fname} {lname}" if fname and lname else (fname or lname or
                                                          ("Student" if cust_type == "student" else "Guest"))
    # Search existing
    existing = None
    if cust_type == "student" and student_num:
        existing = QueueCustomer.query.filter_by(customer_type="student",
                                                 student_number=student_num).first()
    elif cust_type == "guest" and fname and lname:
        existing = (QueueCustomer.query
                    .filter(QueueCustomer.customer_type == "guest",
                            QueueCustomer.firstname.ilike(fname),
                            QueueCustomer.lastname.ilike(lname))
                    .first())

    if existing:
        # Never overwrite the profile of a password-protected account from
        # an unauthenticated walk-in form submission.
        if not existing.password_hash:
            existing.fullname = display
            if fname:
                existing.firstname = fname
            if lname:
                existing.lastname = lname
        return existing

    # Create new
    try:
        new_cust = QueueCustomer(customer_type=cust_type,
                                 student_number=student_num,
                                 firstname=fname,
                                 lastname=lname,
                                 fullname=display)
        db.session.add(new_cust)
        db.session.flush()          # may raise IntegrityError
        return new_cust
    except IntegrityError:
        db.session.rollback()
        if student_num:
            existing = QueueCustomer.query.filter_by(student_number=student_num).first()
            if existing:
                if not existing.password_hash:
                    existing.fullname = display
                    if fname:
                        existing.firstname = fname
                    if lname:
                        existing.lastname = lname
                    db.session.commit()
                return existing
        raise


# --------------------------------------------------
# Config helpers
# --------------------------------------------------
def retrieve_config_value(key: str, fallback: Optional[str] = None) -> Optional[str]:
    row = SystemConfig.query.filter_by(config_key=key).first()
    return row.config_value if row else fallback


def update_config_value(key: str, value: Any) -> None:
    row = SystemConfig.query.filter_by(config_key=key).first()
    if row:
        row.config_value = str(value)
    else:
        row = SystemConfig(config_key=key, config_value=str(value))
        db.session.add(row)
    db.session.commit()


# --------------------------------------------------
# Real-time broadcast
# --------------------------------------------------
# In services.py

def push_queue_update(socketio: SocketIO) -> None:
    """Emit queue state to all connected clients."""
    active_tickets = (QueueTicket.query
                      .options(joinedload(QueueTicket.customer_ref))
                      .filter(QueueTicket.ticket_status.in_(['serving', 'waiting']))
                      .order_by(QueueTicket.issue_time)
                      .all())

    now_serving_obj = next((t for t in active_tickets if t.ticket_status == 'serving'), None)
    waiting_objs = [t for t in active_tickets if t.ticket_status == 'waiting']

    active_serialized = now_serving_obj.serialize() if now_serving_obj else None
    waiting_serialized = [t.serialize() for t in waiting_objs]
    next_serialized = waiting_serialized[0] if waiting_serialized else None

    # Customer live queue includes the currently serving ticket at index 0;
    # Admin dashboard uses waiting_queue for the "Waiting Queue" table.
    combined_queue = list(waiting_serialized)
    if active_serialized:
        combined_queue.insert(0, active_serialized)

    daily_limit = int(retrieve_config_value('daily_ticket_limit', 300))
    today_count = count_todays_tickets()

    payload = {
        "queue": combined_queue,
        "waiting_queue": waiting_serialized,
        "has_queue": bool(active_serialized or waiting_serialized),
        "current_ticket": active_serialized,
        "next_ticket": next_serialized,
        "today_count": today_count,
        "daily_limit": daily_limit,
    }
    socketio.emit("queue_update", payload)
# --------------------------------------------------
# Auth decorator
# --------------------------------------------------
def require_admin_access(func):
    """Enforce admin role on Flask routes."""
    @wraps(func)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Administrative privileges required to access this resource.", "danger")
            return redirect(url_for("admin_login"))
        return func(*args, **kwargs)
    return wrapped