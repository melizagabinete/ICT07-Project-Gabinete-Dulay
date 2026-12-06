# Software Requirements Specification - OJT Manager (Option C)

## 1. Purpose
A centralized portal to track student on-the-job-training hours, daily progress logs, weekly document submissions and faculty/mentor evaluations.

## 2. Users & roles
| Role | Capabilities |
|---|---|
| Student Trainee | Clock in/out, submit daily task logs, upload weekly PDF reports, view live completion progress, export own records |
| Faculty Advisor / Industry Mentor | Review logs, approve/reject rendered hours, grade milestone submissions, define milestones, filter students by risk, export reports |

## 3. Functional requirements
| ID | Requirement |
|---|---|
| FR-1 | Users register (students with placement details; advisors with an invite code), log in and log out. |
| FR-2 | A student can clock in once per day inside their placement period and must clock out with a task description. |
| FR-3 | Hours are computed in the database (`Sum(clock_out - clock_in)`) and only *approved* hours count toward completion. |
| FR-4 | Advisors approve or reject each log (reject requires remarks) or bulk-approve pending logs. |
| FR-5 | Students upload one PDF per assigned milestone. The due date must fall within the approved placement dates. Advisors grade each submission and provide feedback. Prior submissions outside the placement window remain available as read-only history. |
| FR-6 | Advisors filter students by risk status and search by name/company via AJAX. |
| FR-7 | Dashboards render Chart.js charts from JSON endpoints. |
| FR-8 | CSV/PDF exports for advisors (student status) and students (time record). |
| FR-9 | Sensitive activity (logins, reviews, grading, uploads, exports, denied access) is written to an audit log. |

## 4. Non-functional requirements
| ID | Requirement | Implementation |
|---|---|---|
| NFR-1 | RBAC | `RBACMiddleware`: anonymous -> redirect, wrong role -> HTTP 403 |
| NFR-2 | CSRF | Django CSRF middleware; fetch sends `X-CSRFToken` |
| NFR-3 | XSS | Template auto-escaping; JS builds DOM with `createTextNode` only |
| NFR-4 | SQL injection | Django ORM only; no raw SQL |
| NFR-5 | Password storage | PBKDF2-SHA256 with random salt |
| NFR-6 | Secrets | `.env` (git-ignored); `.env.example` committed |
| NFR-7 | Upload safety | size limit + extension + MIME + `%PDF-` signature; random server filename; private storage |
| NFR-8 | Abuse protection | Per-IP rate limiting, stricter on login/signup |
| NFR-9 | Responsive | Bootstrap 5 grid verified for 1200 / 768 / 375 px, no horizontal scroll |
