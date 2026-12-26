# VisionFlow — Authentication, Authorization & UI/UX Plan

## 1. Authentication & Authorization (Backend)
- **Authentication (Who are you?)**:
  - `POST /api/v1/auth/register` — Create account (`bcrypt` hashed password), issue JWT.
  - `POST /api/v1/auth/login` — Verify credentials, issue signed JWT (`HS256`, expiry).
  - `GET /api/v1/auth/me` — Return active user profile & role.
- **Authorization (What can you access?)**:
  - Add `role` column on `users` (`"user"` default, `"admin"` supported).
  - Add `owner_id` foreign key on `jobs` (`users.id`, `ON DELETE CASCADE`, indexed).
  - Alembic migration `0003_add_user_roles_and_job_ownership.py`.
  - Enforce ownership on every `/api/v1/jobs` route:
    - `GET /api/v1/jobs` scopes results to the authenticated user's own videos (admins see all).
    - Accessing, updating, deleting, viewing results, or downloading reports for another user's video returns **`403 Forbidden`**.

## 2. Rich Per-Video Analytics API
- Upgrade `GET /api/v1/jobs/{job_id}/results` to return:
  - Summary counts: `vehicles`, `people`, `total_detections`, `avg_confidence`.
  - Label breakdown: `counts_by_label` (`car`, `person`, `bus`, `truck`, etc.).
  - Per-frame timeline: `timeline` (`frame`, `vehicles`, `people`, `total`).
  - Detection list: `detections` (up to 100 entries with frame number, label, confidence).

## 3. UI/UX Architecture (`visionflow/web/index.html`)
- **Theme System**: Refined Dark & Light modes with CSS tokens, Inter typography, `tabular-nums`, crisp hairline borders, persistent Sun/Moon sliding toggle.
- **Auth View**: Split-screen layout with product story + sample insights card, `Sign In / Create Account` tabs, password visibility toggle, live password strength bar, and clear inline validation.
- **Dashboard Shell (Sidebar + Main Canvas)**:
  - **Overview**: 4 live KPI cards + visual chart comparing Vehicles vs People across recent videos + recent activity list.
  - **Analyze Video**: Drag-and-drop uploader (with file name & size preview) and Live Camera Link tab.
  - **My Videos**: Live search, status filter pills (`All`, `Waiting`, `Analyzing`, `Ready`, `Failed`), clean table with quick actions and click-to-inspect.
  - **Per-Video Detail View**: Slide-over drawer with 4-step status progress (`Uploaded → Queued → Analyzing → Ready`), KPI summary, label distribution bars, per-frame timeline chart, detection table, and authenticated `JSON` / `CSV` report downloads.
- **User-Friendly Copy**: 100% plain language with zero developer jargon.

## 4. Verification
- Verify Alembic migrations `0001 -> 0002 -> 0003` and downgrade path.
- Run full `pytest` suite including `401` (unauthenticated) and `403` (cross-user access) authorization tests.
- Leave changes **uncommitted** for user review.
