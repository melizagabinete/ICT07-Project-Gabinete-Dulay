# REST API Specification

All endpoints return JSON `{"ok": true, ...}` on success and `{"ok": false, "error": "...", "errors": {field: [msgs]}}` on failure.
Every `POST` / `PATCH` / `DELETE` must send the CSRF token in the `X-CSRFToken` header (read from `<meta name="csrf-token">`).

| Status | Meaning |
|---|---|
| 400 | Server-side validation failed (`errors` lists the fields) |
| 401 | Not logged in (`redirect` holds the login URL) |
| 403 | Wrong role, not the owner/assigned advisor, or CSRF failure |
| 404 | Object does not exist **or belongs to someone else** (no ID enumeration) |
| 409 | Business-rule conflict (already clocked in, log locked, ...) |
| 429 | Rate limit exceeded (`Retry-After` header set) |

## Student trainee (`role = student`)
| Method & path | Body / query | Description |
|---|---|---|
| GET `/api/student/summary/` | - | Approved/pending/remaining hours, completion %, risk level, today's and any open log |
| POST `/api/student/clock-in/` | - | Start today's log (one per day, only inside the placement period) |
| POST `/api/student/clock-out/` | `{tasks}` (10-2000 chars) | Close the open log and submit it for review |
| GET `/api/student/logs/` | `?status=&q=&limit=` | List own logs (AJAX filter) |
| PATCH `/api/student/logs/<id>/` | `{tasks}` | Edit tasks; log returns to *pending*. Approved logs are locked (409) |
| DELETE `/api/student/logs/<id>/` | - | Delete a non-approved log |
| GET `/api/student/milestones/` | - | Advisor's milestones merged with the student's submissions |
| POST `/api/student/submissions/` | multipart `milestone_id`, `file` (PDF) | Upload / replace a weekly report (blocked once graded) |
| GET `/api/student/chart/` | - | Last 14 days of hours (approved / pending / rejected) for Chart.js |

## Faculty advisor / industry mentor (`role = advisor`) - scoped to *own advisees only*
| Method & path | Body / query | Description |
|---|---|---|
| GET `/api/advisor/summary/` | - | Totals, risk counts, logs to review, reports to grade |
| GET `/api/advisor/students/` | `?risk=high\|medium\|low\|completed&q=` | Student table (AJAX filter) with ORM-aggregated hours |
| GET `/api/advisor/students/<placement_id>/logs/` | - | One student's logs + summary |
| POST `/api/advisor/students/<placement_id>/approve-all/` | - | Approve every pending, completed log |
| POST `/api/advisor/logs/<id>/review/` | `{action: approve\|reject, remarks}` | Approve or reject (remarks mandatory for reject) |
| GET `/api/advisor/submissions/` | `?status=pending\|graded\|all&q=` | Submitted weekly reports |
| POST `/api/advisor/submissions/<id>/grade/` | `{score, feedback}` | Grade (0..milestone max score) |
| GET / POST `/api/advisor/milestones/` | `{title, description, week_number, due_date, max_score}` | List / create milestones |
| DELETE `/api/advisor/milestones/<id>/` | - | Delete (blocked if it has submissions) |
| GET `/api/advisor/chart/` | - | Risk distribution + progress per student |

## Reports (extra credit - reporting engine)
| Path | Role | Output |
|---|---|---|
| `/reports/advisor/students.csv` / `.pdf` | advisor | Student status table (honours `?risk=` and `?q=`) |
| `/reports/student/logs.csv` | student | Own daily logs |
| `/reports/student/time-record.pdf` | student | Printable daily time record with signature lines |

CSV cells beginning with `= + - @` are prefixed with `'` to prevent spreadsheet formula injection.

## Files
| Path | Access |
|---|---|
| GET `/files/submissions/<id>/` | Owning student or their assigned advisor only; served as `attachment`, `nosniff` |

## Risk rules
`gap = % of placement period elapsed - % of required hours approved`, `idle = days since last log`.
**High**: period over, gap > 25 %, or idle >= 7 days. **Medium**: gap > 10 % or idle >= 4 days. **Low**: otherwise. **Completed**: approved >= required.
