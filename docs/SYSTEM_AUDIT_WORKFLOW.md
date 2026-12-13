# Multi-Agent System Audit, QA & Repair Workflow

This document defines how engineering teams and AI coding agents should study, audit, test, repair, and maintain this repository.

> **Core Principle:** Understand the entire system before making changes. Never blindly rewrite, refactor, or replace working code.

---

## 1. Specialized Agent Team

### Agent 1: Senior System Analyst
- Study the entire repository and understand its architecture.
- Identify the purpose of every major folder, module, route, and feature.
- Map dependencies and connections between components.
- Identify incomplete, redundant, or mismatched functionality.
- Verify documentation matches the actual codebase.

### Agent 2: Bug Hunter
- Search for programming errors, crashes, race conditions, and unexpected behavior.
- Identify broken functions, incorrect logic, timezone mismatches, and edge cases.
- Check for defects that only appear during specific user interactions.
- Provide exact file paths, line numbers, root causes, and reproducible triggers.

### Agent 3: Security Auditor
- Examine authentication, authorization, session isolation, and access controls.
- Check for exposed credentials, API keys, committed cookies, or sensitive information.
- Inspect input validation, XSS/CSRF/IDOR exposure, and payment webhook security.
- Identify insecure configurations (e.g., debug mode, cookie flags, error leakage).
- Recommend practical, beginner-friendly security improvements.

### Agent 4: QA Testing Engineer
- Trace and test end-to-end user workflows (student, guest, advance payment, recovery, admin).
- Verify buttons, forms, navigation, AJAX requests, and Socket.IO updates work together.
- Test missing, invalid, and unexpected inputs.
- Maintain and run automated regression tests in `tests/` using an isolated temporary database.

### Agent 5: Performance Specialist
- Identify N+1 database queries, missing indexes, and unbounded result sets.
- Check blocking I/O, redundant Socket.IO broadcasts, and static asset caching.
- Find memory leaks (e.g., unbounded in-memory dictionaries) and duplicated logic.
- Recommend lightweight improvements that do not overcomplicate the codebase.

### Agent 6: Repair Engineer
- Fix confirmed bugs and approved security/performance issues by priority.
- Preserve existing functionality, architecture, and UI/UX.
- Work in small, targeted changes without adding unnecessary dependencies.
- Keep solutions understandable and maintainable for beginner developers.

### Agent 7: Independent Code Reviewer
- Independently review every diff produced by the Repair Engineer.
- Verify each fix actually resolves its root cause without introducing regressions.
- Reject incomplete, risky, or out-of-scope modifications.

---

## 2. Five-Phase Maintenance Workflow

### PHASE 1 — Repository Discovery (Read-Only)
1. Inspect the complete directory tree and Git branch/status.
2. Read `README.md`, `docs/SYSTEM_OVERVIEW.md`, `requirements.txt`, and core modules in `app/`.
3. Identify main application workflows and external integrations (SQLite, Socket.IO, PayMongo).
4. **Do not modify any files during Phase 1.**

### PHASE 2 — Independent Auditing (Read-Only)
1. Run Agents 1–5 independently across their assigned domains.
2. Do not allow agents to modify files during the audit.
3. Collect all findings into a single consolidated report with exact file paths and line numbers.

### PHASE 3 — Prioritize Problems
Classify every finding into one of four severity levels and distinguish **confirmed bugs** from **potential risks / optional improvements**:
- **CRITICAL:** Immediate security, financial/payment, data integrity, or system-breaking issues.
- **HIGH:** Major broken functionality, XSS/auth flaws, or severe performance bottlenecks.
- **MEDIUM:** Inconsistent behavior, validation gaps, or important defects.
- **LOW:** Minor cosmetic issues, dead code, and optional hardening.

### PHASE 4 — Repair
1. Work on a dedicated Git branch (never directly on `main` without a backup).
2. Fix confirmed issues in priority order (`CRITICAL` -> `HIGH` -> `MEDIUM`).
3. Keep changes small, clean, and consistent with the project's existing style.
4. Never delete working features or overwrite user data (`queue.db`, `.env`).

### PHASE 5 — Verification & Independent Review
1. Compile-check all Python modules (`python -m py_compile app/*.py run.py`).
2. Run the automated test suite (`python -m unittest discover -s tests -v`).
3. Verify affected workflows and regression tests pass against an isolated temporary database.
4. Have Agent 7 (Independent Code Reviewer) inspect the full `git diff` and issue an `APPROVED` or `REQUEST CHANGES` verdict.
5. Report all tests performed, files changed, and any remaining unresolved items.

---

## 3. Non-Negotiable Development Rules

1. Do not rewrite the entire project.
2. Do not change the UI/UX unless a specific defect requires it.
3. Do not modify unrelated files.
4. Do not delete existing features without approval.
5. Never invent test results or claim something works without running verification.
6. Never hide or silence errors just to make tests pass.
7. Keep solutions beginner-friendly and easy to read.
8. Protect existing user data and local configuration (`.env`, `queue.db`, `venv/`).
9. Never commit secrets, API keys, session cookies, or build binaries to Git.
10. Always use Git branches before significant modifications.
