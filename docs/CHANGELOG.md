# Changelog

## 2026-12-13 — Repository Organization, Security & QA Repairs

### Repository Organization
- Moved Flask application from `test.app - Copy/` into `app/` and added a root `run.py` entry point.
- Moved `requirements.txt` and `RISE_QMS.spec` to the repository root (updated `RISE_QMS.spec` paths for `app/`).
- Moved `admin prototype.pptx` out of `templates/` into `docs/assets/admin_prototype.pptx`.
- Added `docs/` (`SYSTEM_OVERVIEW.md`, `PROJECT_STRUCTURE.md`, `SYSTEM_AUDIT_WORKFLOW.md`, `CHANGELOG.md`), `.env.example`, and `tests/test_qflow.py`.
- Removed verified duplicates and clutter from Git tracking: `New folder/` (stale frontend copy), `build/` & `dist/` (generated PyInstaller outputs), `cookies.txt` (committed curl session cookies), `test.json`, and orphaned `templates/settings.html`.
- Expanded root `.gitignore` to cover Python caches, virtual environments, `.env`, `queue.db`, build outputs, cookies, IDE files, and PlatformIO `.pio/` files.

### Security & Bug Fixes
- **Payment Replay & IDOR:** Enforced authentication and ownership on `/payment/return` and `/payment/status/<batch_id>`, ignored untrusted `?kind=` query parameters in favor of database `flow_kind`, and atomically marked `is_used = True` when issuing online tickets or activating advance batches.
- **Session Isolation:** Cleared sessions and stale `lock` cookies on `/account/login` and `/account/signup`, prevented stale lock cookies from hijacking authenticated users on `/`, and protected registered student accounts from unauthenticated name overwrites on `/get_ticket`.
- **XSS & Headers:** Removed `| safe` from flash rendering in `home.html` (preserving trusted `Markup` links while escaping user input), enabled `FLASK_DEBUG` opt-in (default `False`), and added `X-Content-Type-Options`, `X-Frame-Options`, and `Referrer-Policy` headers.
- **Payments & Webhooks:** Gated offline demo payments behind `ALLOW_DEMO_PAYMENTS=1`, added 300s replay tolerance and test/live key separation to `verify_webhook()`, guarded non-JSON and `metadata: null` payloads, and reused HTTP connections via `requests.Session()`.
- **Queue, Recovery & Admin UI:** Fixed UTC range query in `count_todays_tickets()`, eliminated N+1 queries with `joinedload`, fixed guest recovery ID space stripping (`.replace(" ", "")`) and case-insensitive lookup, added flash messages to `recover_ticket.html`, fixed `name_warning.html` dropping pricing/payment method, fixed `customers.html` audio unlock (`unlockAudioOnce()`), fixed `admin.html` 7-column table, duplicate `<main>` tags, waiting queue sync, and button lockups, and allowed browser caching for static CSS/audio files.
