# OJT Manager - Automated Internship & Capstone Tracking System

## Features
**Student trainee** - clock in/out with live timer, daily task logs, weekly PDF report upload, live completion progress bar (approved vs pending), 14-day hours chart, CSV / PDF time record.
**Faculty advisor / mentor** - risk-filtered student table (AJAX), review modal to approve/reject logs, bulk approve, grade submissions, create milestones, risk & progress charts, CSV / PDF exports.
**Extra credit implemented (2 of 3)**
1. Automated PDF / CSV reporting engine (ReportLab) - `backend/app/reports.py`
2. API rate limiting & audit-logging middleware - `backend/app/middleware.py`, `AuditLog` table (viewable in `/admin/`)

## Quick start
Use Python 3.10 or newer for Django 5.2 LTS.

```bash
python -m venv venv 
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env                                 # then edit SECRET_KEY, ADVISOR_INVITE_CODE, DB settings

cd backend
python manage.py migrate                             # applies the committed initial migration
python manage.py seed_demo                            # demo advisors, students, logs, milestones
python manage.py runserver
```
Open http://127.0.0.1:8000/ (keep `DEBUG=True` and `SECURE_COOKIES=False` for local HTTP development).

Run the tests: `python manage.py test app`
Create an admin: `python manage.py createsuperuser` (the admin site is at `/admin/`, where the audit log can be inspected).

### Demo credentials (created by `seed_demo`)
| Role | Username | Password |
|---|---|---|
| Advisor (1st) | `meliza.gabinete` — Meliza Gabinete | `Advisor@12345` |
| Advisor (2nd) | `ej.faye.dulay` — Ej Faye Dulay | `Advisor@12345` |
| Student | `maria`, `juan`, `ana`, `carlo` (advisor Meliza Gabinete) | `Student@12345` |
| Student | `liza`, `paolo` (advisor Ej Faye Dulay) | `Student@12345` |
| Coordinator | `Rizal` | `Coordinator@12345` |
| Company Supervisor | `lara` | `CompanySupervisor@12345` |

Demo students cover low, medium and high risk so the filters and charts have something to show. `python manage.py seed_demo --reset` rebuilds them.
New advisors can self-register with the `ADVISOR_INVITE_CODE` from your `.env`.

### PostgreSQL / MySQL
Set `DB_ENGINE=postgres` (or `mysql`) and the `DB_*` values in `.env`, then `pip install psycopg2-binary` (or `mysqlclient`).

Bootstrap 5.3.3, Bootstrap Icons 1.11.3, and Chart.js 4.4.3 are served from `static/vendor/`. Each directory includes its upstream license.

## Placement and attendance workflows

- **Coordinators** approve student placement dates and required hours from `/coordinator/`. New students wait for approval before attendance and report submission open. Existing placements are carried forward as approved by migration `0002`. An administrator can create a user with the **School Coordinator** role in Django admin. Superusers can also open the coordinator workspace.
- **Company supervisors** accept a placement-specific invitation created by the coordinator. The link expires in seven days, is single use, and can be revoked. An existing supervisor accepts with the matching account. Supervisors can comment on assigned trainees’ completed task logs. The faculty advisor retains approval authority. Supervisor access can be removed by the coordinator.
- **Attendance corrections** are requested from a daily log or from an open clock. The student enters the corrected times and a reason. Advisors see pending requests and decision history. Approval updates the attendance hours and keeps the original and proposed times. Requests are closed as stale if the underlying log changes before approval.
- **In-app reminders** show missing reports due within three days and overdue reports on the student dashboard. Cohort alerts flag overdue reports and trainees with a high attendance risk for the assigned advisor. The dashboard recalculates alerts as data changes.

After updating, install the current requirements and run `python backend/manage.py migrate` from the repository root.

## Project structure
```
backend/            Django project (config/) and the app/ package: models, forms, views/, middleware, services, reports, migrations
static/css, js      Custom CSS and vanilla JS (app.js helpers, auth.js, student.js, advisor.js)
templates/          HTML5 templates (Bootstrap 5)
docs/               ERD.md, SRS.md, API.md
.env.example        Environment template (no secrets)
```
Uploaded PDFs are stored in `media/` (git-ignored, **not** web-accessible) and served only through `/files/submissions/<id>/`.

## Security checklist (rubric mapping)
| Control | Where |
|---|---|
| Password hashing (PBKDF2-SHA256 + salt) | `PASSWORD_HASHERS`, `create_user()` |
| CSRF on every POST/PATCH/DELETE and fetch call | `CsrfViewMiddleware`, `X-CSRFToken` in `app.js` |
| XSS | Django auto-escape; `h()` DOM builder uses text nodes only |
| SQL injection | ORM only, no raw SQL |
| RBAC (redirect / 403) | `RBACMiddleware` + per-object ownership scoping in every view (no IDOR) |
| Upload validation | `validators.py`: size, extension, MIME type, `%PDF-` signature, random filename |
| Secrets isolation | `.env` + `python-dotenv`; `.gitignore` excludes `.env`, `media/`, `venv/` |
| Cookies / headers | HttpOnly, SameSite=Lax, Secure in production, `X-Frame-Options: DENY`, `nosniff` |
| Rate limiting & audit | `RateLimitMiddleware`, `AuditLogMiddleware` |

## API
See [`docs/API.md`](docs/API.md). Database design: [`docs/ERD.md`](docs/ERD.md). Requirements: [`docs/SRS.md`](docs/SRS.md).

## Notes
- Sample data is loaded with the Django management command `seed_demo`; it creates password-hashed demo accounts and date-relative placements/logs. Run it after `migrate`.
- Bootstrap, Bootstrap Icons and Chart.js load from the jsDelivr CDN, so the first page load needs internet access.
- Rate-limit counters use Django's local-memory cache. With several worker processes, switch `CACHES` to Redis/Memcached.
