# OJT Manager - Automated Internship & Capstone Tracking System

## Now Live

The system is online at [ojt-manager.vercel.app](https://ojt-manager.vercel.app).

## Features
**Student trainee** - clock in/out with live timer, daily task logs, weekly PDF report upload, live completion progress bar (approved vs pending), 14-day hours chart, CSV / PDF time record.
**Faculty advisor / mentor** - risk-filtered student table (AJAX), review modal to approve/reject logs, bulk approve, grade submissions, create milestones, risk & progress charts, CSV / PDF exports.
**Extra credit implemented (2 of 3)**
1. Automated PDF / CSV reporting engine (ReportLab) - `backend/app/reports.py`
2. API rate limiting & audit-logging middleware - `backend/app/middleware.py`, `AuditLog` table (viewable in `/admin/`)

## Run locally with SQLite

Use Python 3.10 or newer. From the repository root in PowerShell:

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
.\venv\Scripts\python.exe backend/manage.py migrate
.\venv\Scripts\python.exe backend/manage.py seed_demo
.\venv\Scripts\python.exe backend/manage.py runserver
```

Use `DB_ENGINE=sqlite`, `DEBUG=True`, and `SECURE_COOKIES=False` for the local HTTP demo. Set your own `SECRET_KEY` and set `ADVISOR_INVITE_CODE` if advisors need to self-register.

Open [the local app](http://127.0.0.1:8000/). The migration command applies all pending migrations. Run `python backend/manage.py test app` with the virtual environment active to run the test suite.

### Local demo accounts

`seed_demo` creates the following accounts and sample attendance, milestones, and reports.

| Role | Username | Password |
| --- | --- | --- |
| Faculty advisor | `meliza.gabinete` | `Advisor@12345` |
| Faculty advisor | `ej.faye.dulay` | `Advisor@12345` |
| Student assigned to Meliza | `maria`, `juan`, `ana`, `carlo` | `Student@12345` |
| Student assigned to Ej Faye | `liza`, `paolo` | `Student@12345` |
| Coordinator | `Rizal` | `Coordinator@12345` |
| Companu Supervisor | `lara` | `CompanySupervisor@12345` |

To demo placement approval, run `python backend/manage.py createsuperuser` and open [the coordinator dashboard](http://127.0.0.1:8000/coordinator/). You can also create a separate user with the **School Coordinator** role in [Django Admin](http://127.0.0.1:8000/admin/). To demo supervisor access, generate a placement invitation from the coordinator dashboard and accept it with a test account.

Use `python backend/manage.py seed_demo --reset` only on a disposable demo database, because it deletes and recreates records for the demo accounts. Set up separate credentials for any online demo.

## Hosted PostgreSQL on Neon

The existing SQLite records were migrated to the OJT Manager Neon database and checked against the backup. For the existing Neon database, use the project's connection details and run `python backend/manage.py migrate --check` to confirm the database has the expected schema. Keep `seed_demo` and fixture imports for fresh demo databases.

The PostgreSQL driver is included in `requirements.txt`. For local testing against Neon, use a private `.env` file with the following settings. For Vercel, set each value in the project's Environment Variables.

```dotenv
DB_ENGINE=postgres
DB_HOST=your-neon-host.neon.tech
DB_PORT=5432
DB_NAME=your-database-name
DB_USER=your-database-role
DB_PASSWORD=your-database-password
PGSSLMODE=require
```

Use the values from Neon's connection dialog. The app reads these individual variables. Preserve any additional TLS settings required by the provider, such as `PGCHANNELBINDING=require` if specified by Neon. Keep credentials, connection URLs, database backups, and PDF files out of the repository.

For a MySQL installation, use `DB_ENGINE=mysql`, set the matching `DB_*` variables, and install the optional `mysqlclient` dependency. PostgreSQL is the hosted database verified for this project.

## Deploy to Vercel

The public Vercel Production deployment and the protected Preview use Neon PostgreSQL and the private `ojt-reports` bucket. Open the public demo at [ojt-manager.vercel.app](https://ojt-manager.vercel.app/). Use an OJT Manager demo account to access a dashboard. Preview URLs also require Vercel sign-in.

1. Deploy from the repository root so Vercel can access `requirements.txt`, `templates/`, and `static/` alongside `backend/`. If the GitHub repository is connected, use its Vercel project. For the CLI, link the existing project and run `vercel deploy --target=preview` to use the Preview variables. Vercel detects `backend/manage.py` and collects static assets during the Django build. See the [Vercel Django guide](https://vercel.com/docs/frameworks/full-stack/django).
2. Set the Neon variables above. For production, set `DEBUG=False`, generate a separate `SECRET_KEY`, and set `SECURE_COOKIES=True`. Use the actual deployment hostname in `ALLOWED_HOSTS` (for example, `your-project.vercel.app`) and its full HTTPS origin in `CSRF_TRUSTED_ORIGINS`.
3. For private Neon Object Storage, set `S3_BUCKET_NAME`, `S3_ENDPOINT_URL`, `S3_REGION_NAME`, `S3_ACCESS_KEY_ID`, and `S3_SECRET_ACCESS_KEY` in Vercel. The transferred reports retain the keys stored in PostgreSQL, such as `submissions/<placement-id>/<file>.pdf`. The app checks permission before serving a report. See [Vercel file system support](https://vercel.com/docs/functions/runtimes#file-system-support).
4. Test a preview deployment over HTTPS. Check login, student and advisor dashboards, and an authorized PDF upload and download before sharing the production URL. If PDFs pass through the Django function, use `MAX_UPLOAD_SIZE_MB=4` to leave room under Vercel's default 4.5 MB request limit. See the [Vercel payload limit](https://vercel.com/docs/errors/function_payload_too_large).

Bootstrap 5.3.3, Bootstrap Icons 1.11.3, and Chart.js 4.4.3 are served from `static/vendor/`. Each library includes its upstream license.

## Placement and attendance workflows

- **Coordinators** approve student placement dates and required hours from `/coordinator/`. New students wait for approval before attendance and report submission open. Existing placements are carried forward as approved by migration `0002`. An administrator can create a user with the **School Coordinator** role in Django admin. Superusers can also open the coordinator workspace.
- **Company supervisors** accept a placement-specific invitation created by the coordinator. The link expires in seven days, is single use, and can be revoked. An existing supervisor accepts with the matching account. Supervisors can comment on assigned trainees’ completed task logs. The faculty advisor retains approval authority. Supervisor access can be removed by the coordinator.
- **Attendance corrections** are requested from a daily log or from an open clock. The student enters the corrected times and a reason. Advisors see pending requests and decision history. Approval updates the attendance hours and keeps the original and proposed times. Requests are closed as stale if the underlying log changes before approval.
- **Weekly reports** are assigned when their due date falls within the trainee’s approved placement, including both start and end dates. Existing submissions outside those dates remain visible as read-only history. Advisors set dated milestones for each placement window.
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
Local PDF uploads are stored in the Git-ignored `media/` directory. The app serves them through the permission-checked `/files/submissions/<id>/` route.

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
- Rate-limit counters use Django's local-memory cache. With several worker processes, switch `CACHES` to Redis/Memcached.
