# Project Structure

```text
Queue-management-System/
│
├── app/                              # Main Flask web application
│   ├── apps12.py                     # Flask app, routes, Socket.IO handlers, config
│   ├── models.py                     # SQLAlchemy ORM database models
│   ├── services.py                   # Queue logic, pricing catalog, login throttle
│   ├── payments.py                   # PayMongo Checkout & webhook signature verification
│   ├── cli.py                        # Flask CLI commands (initdb, create_admin, etc.)
│   ├── error_handlers.py             # Custom 404, 403, and 500 error handlers
│   ├── templates/                    # Jinja2 HTML templates
│   │   ├── home.html                 # Public ticket request page
│   │   ├── customers.html            # Live customer queue dashboard & audio alerts
│   │   ├── recover_ticket.html       # Ticket recovery form
│   │   ├── name_warning.html         # Duplicate name confirmation page
│   │   ├── account_login.html        # Student account login
│   │   ├── account_signup.html       # Student account registration
│   │   ├── account_dashboard.html    # Unused prepaid document batches
│   │   ├── pay_advance.html          # Advance document payment page
│   │   ├── payment_processing.html   # PayMongo confirmation polling screen
│   │   ├── admin_login.html          # Admin login page
│   │   ├── admin.html                # Admin queue control dashboard
│   │   ├── history.html              # Served & no-show ticket history
│   │   └── 404.html                  # Not Found page
│   └── static/                       # Static frontend assets
│       └── css/
│           ├── student.css
│           ├── account.css
│           ├── admin.css
│           ├── login.css
│           ├── name_warning.css
│           └── sound/
│               ├── ring1.mp3
│               ├── ring2.mp3
│               └── check.mp3
│
├── docs/                             # Project documentation & design assets
│   ├── SYSTEM_OVERVIEW.md            # Architecture, models, routes, security controls
│   ├── PROJECT_STRUCTURE.md          # This directory guide
│   ├── SYSTEM_AUDIT_WORKFLOW.md      # Multi-agent audit, QA & repair process
│   ├── CHANGELOG.md                  # Notable fixes and structural updates
│   └── assets/
│       └── admin_prototype.pptx      # Original admin dashboard UI mockup
│
├── tests/                            # Automated QA & security regression tests
│   └── test_qflow.py                 # Isolated SQLite test suite (unittest)
│
├── .env.example                      # Template for local environment variables
├── .gitignore                        # Excludes venv, .env, queue.db, build/dist, .pio/
├── README.md                         # Project introduction and setup guide
├── requirements.txt                  # Python dependencies
├── RISE_QMS.spec                     # PyInstaller packaging specification
└── run.py                            # Beginner-friendly application entry point
```

## Local-Only Files (Git-Ignored)

These files stay on your machine and are intentionally excluded from GitHub:
- `.env` — Private API keys and session secrets.
- `app/queue.db` — Local SQLite database and user records.
- `venv/` / `.venv/` — Local Python virtual environment.
- `build/` and `dist/` — Generated PyInstaller build outputs.
- `queue-display/.pio/` — Generated PlatformIO build files (when ESP32 firmware is added).
