
import os
import hmac
import hashlib
import time
import requests

PAYMONGO_API = "https://api.paymongo.com/v1"
SECRET_KEY = os.environ.get("PAYMONGO_SECRET_KEY", "")
WEBHOOK_SECRET = os.environ.get("PAYMONGO_WEBHOOK_SECRET", "")

# Only enable live/sandbox PayMongo calls when a secret key is configured.
PAYMONGO_ENABLED = bool(SECRET_KEY)

# Explicit opt-in for local demo/mock instant-paid mode when PayMongo is unset.
ALLOW_DEMO_PAYMENTS = os.environ.get("ALLOW_DEMO_PAYMENTS", "0") == "1"

SERVICE_FEE_CENTAVOS = 0  # add a convenience fee here if you ever want one
WEBHOOK_TOLERANCE_SECONDS = 300  # reject replayed webhooks older than 5 minutes

_http_session = requests.Session()


def _auth():
    return (SECRET_KEY, "")   # PayMongo uses basic auth: secret key as username


def create_checkout_session(line_items, batch_id, description,
                            success_url, cancel_url):
                            
    for item in line_items:
        item.setdefault("currency", "PHP")

    attributes = {
        "send_email_receipt": False,
        "show_description": True,
        "show_line_items": True,
        "description": description,
        "line_items": line_items,
        "payment_method_types": ["gcash", "paymaya", "card"],
        "reference_number": batch_id,          # <-- we look the batch up by this
        "success_url": success_url,
        "cancel_url": cancel_url,
        "metadata": {"batch_id": batch_id},    # also in metadata as backup
    }
    resp = _http_session.post(
        f"{PAYMONGO_API}/checkout_sessions",
        auth=_auth(),
        json={"data": {"attributes": attributes}},
        timeout=(5, 15),
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"PayMongo rejected checkout: {resp.status_code} {resp.text}")

    data = resp.json()["data"]
    attrs = data.get("attributes", {})
    payment_intent = attrs.get("payment_intent") or {}
    payment_intent_id = (
        payment_intent.get("id", "")
        if isinstance(payment_intent, dict)
        else attrs.get("payment_intent_id", "")
    )
    return {
        "checkout_id": data["id"],
        "checkout_url": attrs["checkout_url"],
        "payment_intent_id": payment_intent_id,
    }


def fetch_checkout_payment_status(checkout_id: str) -> str:
    """Ask PayMongo directly whether a Checkout Session has been paid.

    Returns 'paid', 'expired', 'pending', or '' on error.
    """
    if not PAYMONGO_ENABLED or not checkout_id:
        return ""
    try:
        resp = _http_session.get(
            f"{PAYMONGO_API}/checkout_sessions/{checkout_id}",
            auth=_auth(),
            timeout=(5, 10),
        )
        if resp.status_code != 200:
            return ""
        attrs = (resp.json().get("data") or {}).get("attributes") or {}
        payments = attrs.get("payments") or []
        for p in payments:
            p_status = ((p.get("attributes") or {}).get("status") or "").lower()
            if p_status == "paid":
                return "paid"
        pi = attrs.get("payment_intent") or {}
        if isinstance(pi, dict):
            pi_status = ((pi.get("attributes") or {}).get("status") or "").lower()
            if pi_status == "succeeded":
                return "paid"
        sess_status = (attrs.get("status") or "").lower()
        if sess_status == "expired":
            return "expired"
        return "pending"
    except Exception:
        return ""


def verify_webhook(raw_body: bytes, signature_header: str) -> bool:
    """
    PayMongo-Signature format:  t=<ts>,te1=<hex>,li1=<hex> (or te=...,li=...)
    Signed payload is:  f"{timestamp}.{raw_body.decode()}"
    """
    if not WEBHOOK_SECRET or not signature_header:
        return False
    try:
        parts = dict(p.strip().split("=", 1) for p in signature_header.split(",") if "=" in p)
        timestamp = parts["t"]
        ts_int = int(timestamp)
        if abs(time.time() - ts_int) > WEBHOOK_TOLERANCE_SECONDS:
            return False
        expected = hmac.new(
            WEBHOOK_SECRET.encode(),
            f"{timestamp}.{raw_body.decode('utf-8')}".encode(),
            hashlib.sha256,
        ).hexdigest()
        # Check test signatures when using a test key, live signatures otherwise
        is_test_mode = SECRET_KEY.startswith("sk_test_") or not SECRET_KEY
        candidate_keys = ("te1", "te2", "te") if is_test_mode else ("li1", "li2", "li")
        for key in candidate_keys:
            if parts.get(key) and hmac.compare_digest(parts[key], expected):
                return True
        return False
    except Exception:
        return False