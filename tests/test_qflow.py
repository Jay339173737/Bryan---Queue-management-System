"""Automated QA & Security Regression Suite for QFlow (isolated temporary SQLite DB).

Run from the repository root:
    python -m unittest discover -s tests -v
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT_DIR, "app")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

# Configure safe isolated test environment BEFORE importing apps12
os.environ["SECRET_KEY"] = "test-secret-key-for-qa-suite"
os.environ["PAYMONGO_SECRET_KEY"] = ""
os.environ["PAYMONGO_WEBHOOK_SECRET"] = "whsk_test_secret_123"
os.environ["ALLOW_DEMO_PAYMENTS"] = "0"

import app as apps12  # noqa: E402
import services  # noqa: E402
from models import (  # noqa: E402
    db,
    AdminUser,
    QueueCustomer,
    QueueTicket,
    AdvancePayment,
    SystemConfig,
)


class QFlowQATestSuite(unittest.TestCase):
    def setUp(self):
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".db")
        apps12.app.config["TESTING"] = True
        apps12.app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{self.db_path}"
        apps12.app.config["SESSION_COOKIE_SECURE"] = False
        services._failed_logins.clear()
        with apps12.app.app_context():
            db.drop_all()
            db.create_all()
            admin = AdminUser(username="admin", role="admin")
            admin.set_password("admin123")
            db.session.add(admin)
            db.session.add(SystemConfig(config_key="daily_ticket_limit", config_value="300"))
            db.session.commit()
        self.client = apps12.app.test_client()

    def tearDown(self):
        with apps12.app.app_context():
            db.session.remove()
            db.engine.dispose()
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.unlink(self.db_path)

    def _signup_and_login(self, client, sid="M-1001", first="Juan", last="Cruz", pw="secret123"):
        return client.post("/account/signup", data={
            "student_id": sid,
            "first_name": first,
            "last_name": last,
            "password": pw,
            "confirm_password": pw,
        }, follow_redirects=True)

    def _admin_login(self, client):
        return client.post("/admin/login", data={
            "username": "admin",
            "password": "admin123",
        }, follow_redirects=True)

    def test_guest_cash_ticket_no_spaces_in_id(self):
        resp = self.client.post("/get_ticket", data={
            "user_type": "guest",
            "first_name": "Maria",
            "last_name": "Dela Cruz",
            "reason": "Consultation",
            "payment_method": "cash",
        }, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        with apps12.app.app_context():
            cust = QueueCustomer.query.filter_by(firstname="Maria").first()
            ticket = QueueTicket.query.filter_by(customer_ref_id=cust.id).first()
            self.assertEqual(cust.student_number, f"#{ticket.id}delacruz")

    def test_document_pricing_and_reflected_xss_escaping(self):
        resp = self.client.post("/get_ticket", data={
            "user_type": "student",
            "student_id": "S-2001",
            "first_name": "Ana",
            "last_name": "Reyes",
            "reason": "Document Request",
            "doc_list": ["COR", "Diploma"],
            "payment_method": "cash",
        }, follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        with apps12.app.app_context():
            tk = QueueTicket.query.first()
            self.assertEqual(tk.amount_due, 200)
            self.assertEqual(tk.visit_reason, "Documents - COR, Diploma")

        c2 = apps12.app.test_client()
        resp2 = c2.post("/get_ticket", data={
            "user_type": "student",
            "student_id": "S-2002",
            "first_name": "Bad",
            "last_name": "Doc",
            "reason": "Document Request",
            "doc_list": ["<script>alert(1)</script>"],
            "payment_method": "cash",
        }, follow_redirects=True)
        self.assertEqual(resp2.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", resp2.data)
        self.assertIn(b"&lt;script&gt;alert(1)&lt;/script&gt;", resp2.data)

    def test_duplicate_warning_preserves_pricing(self):
        self.client.post("/get_ticket", data={
            "user_type": "student",
            "student_id": "S-3001",
            "first_name": "Pedro",
            "last_name": "Santos",
            "reason": "Consultation",
            "payment_method": "cash",
        })
        c2 = apps12.app.test_client()
        warn_resp = c2.post("/get_ticket", data={
            "user_type": "student",
            "student_id": "S-3002",
            "first_name": "Pedro",
            "last_name": "Santos",
            "reason": "Document Request",
            "doc_list": ["COR"],
            "payment_method": "cash",
        })
        self.assertEqual(warn_resp.status_code, 200)
        self.assertIn(b'name="doc_list" value="COR"', warn_resp.data)
        self.assertIn(b'name="payment_method" value="cash"', warn_resp.data)

        cont_resp = c2.post("/get_ticket", data={
            "user_type": "student",
            "student_id": "S-3002",
            "first_name": "Pedro",
            "last_name": "Santos",
            "reason": "Document Request",
            "doc_list": ["COR"],
            "payment_method": "cash",
            "force": "true",
        }, follow_redirects=True)
        self.assertEqual(cont_resp.status_code, 200)
        with apps12.app.app_context():
            c_rec = QueueCustomer.query.filter_by(student_number="S-3002").first()
            tk = QueueTicket.query.filter_by(customer_ref_id=c_rec.id).first()
            self.assertEqual(tk.amount_due, 50)

    def test_online_payment_unavailable_without_demo_flag(self):
        self._signup_and_login(self.client, sid="M-5001")
        resp = self.client.post("/get_ticket", data={
            "reason": "Document Request",
            "doc_list": ["COR"],
            "payment_method": "online",
        }, headers={"X-Requested-With": "XMLHttpRequest"})
        self.assertEqual(resp.status_code, 503)
        self.assertIn("unavailable", resp.get_json()["message"].lower())
        with apps12.app.app_context():
            self.assertEqual(QueueTicket.query.count(), 0)

    def test_ticket_recovery_case_insensitive_and_flash(self):
        self.client.post("/get_ticket", data={
            "user_type": "guest",
            "first_name": "Leo",
            "last_name": "Garcia",
            "reason": "Consultation",
            "payment_method": "cash",
        })
        with apps12.app.app_context():
            tid = QueueTicket.query.first().id

        c2 = apps12.app.test_client()
        fail_resp = c2.post("/recover_ticket", data={
            "student_id": "#999wrong",
            "first_name": "Leo",
            "last_name": "Garcia",
        }, follow_redirects=True)
        self.assertIn(b"No active ticket found", fail_resp.data)

        ok_resp = c2.post("/recover_ticket", data={
            "student_id": f"#{tid}Garcia",
            "first_name": "Leo",
            "last_name": "Garcia",
        }, follow_redirects=True)
        self.assertEqual(ok_resp.status_code, 200)
        self.assertIn(f"Ticket #{tid} recovered".encode(), ok_resp.data)

    def test_lock_cookie_cleared_on_account_login(self):
        self.client.post("/get_ticket", data={
            "user_type": "guest",
            "first_name": "Alice",
            "last_name": "One",
            "reason": "Consultation",
            "payment_method": "cash",
        })
        resp = self._signup_and_login(self.client, sid="M-7002", first="Bob", last="Two")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Bob Two", resp.data)
        with self.client.session_transaction() as sess:
            with apps12.app.app_context():
                bob = QueueCustomer.query.filter_by(student_number="M-7002").first()
                self.assertEqual(sess["user_id"], bob.id)
                self.assertTrue(sess["authenticated"])

    def test_signup_validation_and_registered_account_protection(self):
        resp = self.client.post("/account/signup", data={
            "student_id": "M-8001",
            "first_name": "",
            "last_name": "",
            "password": "password123",
            "confirm_password": "password123",
        }, follow_redirects=True)
        self.assertIn(b"required", resp.data)
        with apps12.app.app_context():
            self.assertIsNone(QueueCustomer.query.filter_by(student_number="M-8001").first())

        self._signup_and_login(self.client, sid="M-8002", first="Real", last="Student")
        attacker = apps12.app.test_client()
        atk_resp = attacker.post("/get_ticket", data={
            "user_type": "student",
            "student_id": "M-8002",
            "first_name": "Hacked",
            "last_name": "Name",
            "reason": "Consultation",
            "payment_method": "cash",
        }, follow_redirects=True)
        self.assertIn(b"registered account", atk_resp.data)
        with apps12.app.app_context():
            real = QueueCustomer.query.filter_by(student_number="M-8002").first()
            self.assertEqual(real.fullname, "Real Student")
            self.assertEqual(QueueTicket.query.count(), 0)

    def test_payment_return_replay_idor_and_dashboard_filtering(self):
        self._signup_and_login(self.client, sid="M-9001", first="Payer", last="One")
        with apps12.app.app_context():
            payer = QueueCustomer.query.filter_by(student_number="M-9001").first()
            db.session.add(AdvancePayment(
                customer_id=payer.id, document_name="Documents - COR", price=50,
                payment_status="paid", is_used=False, payment_batch_id="batch-ticket-1",
                flow_kind="ticket",
            ))
            db.session.add(AdvancePayment(
                customer_id=payer.id, document_name="Diploma", price=150,
                payment_status="pending", is_used=False, payment_batch_id="batch-pending-1",
                flow_kind="advance",
            ))
            db.session.add(AdvancePayment(
                customer_id=payer.id, document_name="CAV", price=80,
                payment_status="paid", is_used=False, payment_batch_id="batch-adv-1",
                flow_kind="advance",
            ))
            db.session.commit()

        dash = self.client.get("/account/dashboard")
        self.assertIn(b"CAV", dash.data)
        self.assertNotIn(b"Diploma", dash.data)
        self.assertNotIn(b"Documents - COR", dash.data)

        anon = apps12.app.test_client()
        self.assertEqual(anon.get("/payment/status/batch-ticket-1").status_code, 401)
        self.assertEqual(anon.get("/payment/return?batch_id=batch-ticket-1&kind=ticket").status_code, 302)

        tamper = self.client.get("/payment/return?batch_id=batch-adv-1&kind=ticket", follow_redirects=False)
        self.assertIn("/account/dashboard", tamper.location)
        with apps12.app.app_context():
            self.assertEqual(QueueTicket.query.count(), 0)

        first_return = self.client.get("/payment/return?batch_id=batch-ticket-1&kind=ticket", follow_redirects=True)
        self.assertEqual(first_return.status_code, 200)
        with apps12.app.app_context():
            self.assertEqual(QueueTicket.query.count(), 1)
            row = AdvancePayment.query.filter_by(payment_batch_id="batch-ticket-1").first()
            self.assertTrue(row.is_used)
            tk = QueueTicket.query.first()
            tk.ticket_status = "served"
            db.session.commit()

        replay = self.client.get("/payment/return?batch_id=batch-ticket-1&kind=ticket", follow_redirects=True)
        self.assertEqual(replay.status_code, 200)
        with apps12.app.app_context():
            self.assertEqual(QueueTicket.query.count(), 1)

        act = self.client.post("/account/activate-batch/batch-adv-1", follow_redirects=True)
        self.assertEqual(act.status_code, 200)
        with apps12.app.app_context():
            adv_tk = QueueTicket.query.filter_by(payment_method="advance").first()
            self.assertIsNotNone(adv_tk)
            self.assertEqual(adv_tk.amount_due, 80)

    def test_admin_lifecycle_and_ack_ownership(self):
        self.client.post("/get_ticket", data={
            "user_type": "guest",
            "first_name": "Cust",
            "last_name": "One",
            "reason": "Consultation",
            "payment_method": "cash",
        })
        with apps12.app.app_context():
            tid = QueueTicket.query.first().id

        c2 = apps12.app.test_client()
        c2.post("/get_ticket", data={
            "user_type": "guest",
            "first_name": "Cust",
            "last_name": "Two",
            "reason": "Consultation",
            "payment_method": "cash",
        })
        self.assertEqual(c2.post("/ack_ticket", data={"ticket_id": tid, "info": "INITIAL_CALL_ACK"}).status_code, 403)

        admin_c = apps12.app.test_client()
        self._admin_login(admin_c)
        lim_resp = admin_c.post("/admin/dashboard", data={"daily_limit": "9999"}, follow_redirects=True)
        self.assertIn(b"between 1 and 1000", lim_resp.data)

        admin_c.post("/admin/serve_next")
        self.assertEqual(self.client.post("/ack_ticket", data={"ticket_id": tid, "info": "INITIAL_CALL_ACK"}).status_code, 200)
        self.assertEqual(self.client.post("/ack_ticket", data={"ticket_id": tid, "info": "EVIL"}).status_code, 400)

        for _ in range(4):
            admin_c.post("/admin/recall")
        with apps12.app.app_context():
            self.assertEqual(QueueTicket.query.get(tid).recall_count, 3)

        dash_html = admin_c.get("/admin/dashboard").data.decode("utf-8")
        self.assertIn("pay-dot", dash_html)
        self.assertNotIn("N>QFlow", dash_html)

    def test_webhook_verification_and_malformed_json(self):
        with apps12.app.app_context():
            cust = QueueCustomer(customer_type="student", student_number="W-1", fullname="Web User")
            db.session.add(cust)
            db.session.flush()
            db.session.add(AdvancePayment(
                customer_id=cust.id, document_name="COR", price=50,
                payment_status="pending", payment_batch_id="wb-1", flow_kind="advance",
            ))
            db.session.commit()

        payload_dict = {
            "data": {
                "attributes": {
                    "type": "checkout_session.payment.paid",
                    "data": {
                        "attributes": {
                            "reference_number": "wb-1",
                            "metadata": None,
                        }
                    }
                }
            }
        }
        raw = json.dumps(payload_dict).encode("utf-8")
        ts = str(int(time.time()))
        sig = hmac.new(b"whsk_test_secret_123", f"{ts}.{raw.decode()}".encode(), hashlib.sha256).hexdigest()

        ok = self.client.post("/paymongo/webhook", data=raw, content_type="application/json",
                              headers={"Paymongo-Signature": f"t={ts},te1={sig}"})
        self.assertEqual(ok.status_code, 200)
        with apps12.app.app_context():
            self.assertEqual(AdvancePayment.query.filter_by(payment_batch_id="wb-1").first().payment_status, "paid")

        old_ts = str(int(time.time()) - 600)
        old_sig = hmac.new(b"whsk_test_secret_123", f"{old_ts}.{raw.decode()}".encode(), hashlib.sha256).hexdigest()
        stale = self.client.post("/paymongo/webhook", data=raw, content_type="application/json",
                                 headers={"Paymongo-Signature": f"t={old_ts},te1={old_sig}"})
        self.assertEqual(stale.status_code, 400)

        bad_raw = b"not-json"
        bad_sig = hmac.new(b"whsk_test_secret_123", f"{ts}.not-json".encode(), hashlib.sha256).hexdigest()
        bad = self.client.post("/paymongo/webhook", data=bad_raw, content_type="text/plain",
                               headers={"Paymongo-Signature": f"t={ts},te1={bad_sig}"})
        self.assertEqual(bad.status_code, 400)

    def test_security_headers_and_static_caching(self):
        html_resp = self.client.get("/")
        self.assertEqual(html_resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(html_resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(html_resp.headers.get("Referrer-Policy"), "same-origin")
        self.assertIn("no-store", html_resp.headers.get("Cache-Control", ""))

        css_resp = self.client.get("/static/css/student.css")
        self.assertEqual(css_resp.status_code, 200)
        self.assertNotIn("no-store", css_resp.headers.get("Cache-Control", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
