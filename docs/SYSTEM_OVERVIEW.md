# QFlow System Overview

QFlow is a lightweight web-based queue management system built for a registrar's office. Students and visitors request tickets from their phones, track their live queue position with audio alerts, pay at the counter or online via PayMongo, and get called in real time by office staff from the admin dashboard.

---

## Architecture

```text
Browser (Student / Guest / Admin)
   │
   ├── HTTP (Flask routes in app/apps12.py)
   └── WebSocket (Flask-SocketIO real-time updates)
          │
          ├── Business Logic (app/services.py)
          ├── Payments & Webhooks (app/payments.py -> PayMongo API v1)
          └── SQLite Database (SQLAlchemy ORM in app/models.py -> app/queue.db)
```

---

## Database Models (`app/models.py`)

| Model | Table | Purpose |
|---|---|---|
| `AdminUser` | `admin_users` | Admin credentials (Werkzeug password hashing) and roles |
| `QueueCustomer` | `queue_customers` | Students (with optional account password) and walk-in guests |
| `QueueTicket` | `queue_tickets` | Individual queue tickets (`waiting`, `serving`, `served`, `no_show`), recall counts, payment status, and `amount_due` |
| `SystemConfig` | `system_config` | Key-value settings (`daily_ticket_limit`, `queue_flow_status`, `resume_time_display`) |
| `TicketAcknowledgement` | `ticket_acknowledgements` | Logs when a called customer clicks OK (`INITIAL_CALL_ACK`, `RECALL_ACK`) |
| `AdvancePayment` | `advance_payments` | Tracks prepaid document batches (`flow_kind="advance"`) and online ticket checkouts (`flow_kind="ticket"`) |

---

## Core Workflows

### 1. Walk-in / Student Ticket Request (`POST /get_ticket`)
- Validates customer identity (logged-in account, walk-in student, or guest).
- Computes document prices strictly on the server from `DOCUMENT_PRICES` (`app/services.py`).
- Checks duplicate active names (`name_warning.html`), daily ticket limit, and existing active tickets.
- Issues a `QueueTicket`, sets a signed IP+UA `lock` cookie, and broadcasts `queue_update` via Socket.IO.
- For guests, auto-generates a Guest Recovery ID (`#<ticket_id><lastname>` without spaces).

### 2. Online & Advance Payments (`/account/pay-advance`, `/paymongo/webhook`, `/payment/return`)
- Creates a PayMongo Checkout Session (`app/payments.py`) and stores `AdvancePayment` rows as `pending`.
- PayMongo sends `checkout_session.payment.paid` to `POST /paymongo/webhook`, verified with HMAC-SHA256 and a 300-second replay tolerance window.
- `/payment/return` and `/payment/status/<batch_id>` verify account ownership, trust `flow_kind` from the database, and atomically mark `is_used = True` when issuing a ticket.
- Prepaid `advance` batches appear on `/account/dashboard` and are converted into a queue ticket via `POST /account/activate-batch/<batch_id>`.

### 3. Admin Dashboard (`/admin/dashboard`)
- Protected by `@require_admin_access` and IP+username brute-force throttling (5 attempts / 10 minutes).
- Supports **Serve Next**, **Recall** (up to 3 times), **No-Show**, **Pause/Resume Queue**, **Break Announcement Banner**, **Daily Ticket Limit**, and **History** (`/admin/history`, capped at 200 most recent served/no-show records).

---

## Real-Time Socket.IO Events

| Event | Direction | Purpose |
|---|---|---|
| `join` | Client -> Server | Joins customer's server-verified `session["user_id"]` room |
| `queue_update` | Server -> Client | Broadcasts `queue`, `waiting_queue`, `current_ticket`, `next_ticket`, `today_count`, `daily_limit` |
| `ticket_status` | Server -> Room | Alerts the called/recalled customer |
| `force_logout` | Server -> Room | Notifies customer when marked served or no-show |
| `announcement` | Server -> All | Broadcasts queue status toasts |
| `flow_status_update` | Server -> All | Updates admin pause/active switch across tabs |
| `break_announcement` | Server -> All | Shows/hides the break resume banner on home & customer pages |
| `ack_log` | Server -> All | Notifies admin when a called customer clicks OK |

---

## Implemented Security Controls

- **Passwords:** Salted Werkzeug password hashing (`models.py`).
- **Pricing:** Server-side `DOCUMENT_PRICES` catalog; client totals are ignored (`services.py`).
- **Session & Cookie Security:** `HttpOnly`, `SameSite=Lax`, signed `lock` cookie, `session.clear()` on login/signup, lock cookie isolation across accounts (`apps12.py`).
- **XSS Protection:** Jinja2 autoescaping enabled on flash messages; `escapeHtml()` used for Socket.IO DOM rendering.
- **Webhook Verification:** HMAC-SHA256 signature verification, 300s timestamp freshness check, and test/live key separation (`payments.py`).
- **Response Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
- **Login Throttling:** In-memory lockout (5 failed attempts / 10 min) on both `/admin/login` and `/account/login`.
