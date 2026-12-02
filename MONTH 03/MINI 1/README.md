# VolunteerConnect - Live Shift Planner

**Framework:** Django 5 (`SRS 10` Assigned Project)  
**Purpose:** Multi-role community volunteer shift coordination portal with atomic seat locking, overlap prevention, role approval workflows, live two-browser synchronization, and immutable audit logging.

---

## Key Features

- **Role-Based Entry & Self-Service Signup (`/accounts/signup/`)**:
  - Volunteers gain instant access to browse and reserve shifts.
  - Users requesting **Zone Lead** or **Organizer** roles start with safe least-privilege (`Volunteer`) until approved in the **Coordinator Hub**.
- **Strict Concurrency & Consistency (`core/services.py`)**:
  - Atomic `transaction.atomic()` + `select_for_update()` row locking on both `Volunteer` and `Shift`.
  - Partial `UniqueConstraint` preventing duplicate active signups (`uniq_active_shift_volunteer_signup`).
  - Automatic time-overlap rejection across confirmed shifts.
  - Idempotency key deduplication for retries/double-clicks.
  - Mid-session capacity updates with optimistic `version` checks and preserved audit history.
- **Real-Time Live Updates (`/api/live-state/` + `static/js/live_planner.js`)**:
  - Smart 2.5-second JSON polling updates shift occupancy bars, vacancies, KPI counters, and announcements across multiple open browsers without page reloads.
  - Displays live `Synced HH:MM:SS` indicator, `STALE` warning, and `DISCONNECTED` safety banner (pausing live action buttons when offline; includes a `Simulate Offline` toggle for live demos).
  - *Justification*: Smart JSON polling over WSGI works reliably on standard `runserver`, Gunicorn, and SQLite without requiring Redis/ASGI channel layers, while still guaranteeing sub-3s freshness and explicit disconnected-state feedback.
- **Immutable Audit History (`/audit/`)**:
  - Logs actor, timestamp, action, entity ID, `old_state`, `new_state`, `result` (`SUCCESS` / `CONFLICT` / `REJECTED`), and reason.

---

## Clean Environment Setup & Run Instructions

1. **Create & activate a virtual environment (optional if Django is installed globally):**
   ```bash
   python -m venv venv
   # Windows:
   venv\Scripts\activate
   # macOS/Linux:
   source venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables:**
   ```bash
   copy .env.example .env   # Windows
   # or: cp .env.example .env
   ```
   Update `DJANGO_SECRET_KEY` in `.env` for non-local deployments.

4. **Apply database migrations & seed synthetic demo data:**
   ```bash
   python manage.py makemigrations core
   python manage.py migrate
   python manage.py seed_data
   ```

5. **Run the automated test suite (16 tests):**
   ```bash
   python manage.py test
   ```

6. **Start the development server:**
   ```bash
   python manage.py runserver
   ```
   Open `http://127.0.0.1:8000/` in two browser windows to test live two-browser synchronization.

---

## Synthetic Demo Accounts (Seeded by `seed_data`)

All synthetic demo accounts share the local evaluation password `DemoPass!2026` (never use in production):

| Username | Role | Status |
|---|---|---|
| `vol_ananya` | Volunteer | Approved |
| `vol_rohan` | Volunteer | Approved |
| `vol_sneha` | Volunteer (Pending Zone Lead) | Awaiting Approval |
| `lead_priya` | Zone Lead (North Gate) | Approved |
| `org_arjun` | Organizer | Approved |
| `admin_maya` | Administrator | Approved |
