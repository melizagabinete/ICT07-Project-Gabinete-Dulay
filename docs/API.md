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
| GET `/api/student/milestones/` | - | Assigned milestones due within the approved placement dates, plus past submission history. Includes `can_upload`, `overdue`, and `reminder`. |
| POST `/api/student/submissions/` | multipart `milestone_id`, `file` (PDF) | Upload or replace a report for an assigned milestone within the placement dates (blocked once graded). |
| GET `/api/student/chart/` | - | Last 14 days of hours (approved / pending / rejected) for Chart.js |

## Faculty advisor / industry mentor (`role = advisor`) - scoped to *own advisees only*
| Method & path | Body / query | Description |
|---|---|---|
| GET `/api/advisor/summary/` | - | Totals, risk counts, logs to review, reports to grade |
| GET `/api/advisor/students/` | `?risk=high\|medium\|low\|completed&q=` | Students with ORM-aggregated hours. Add `pending=1` to show only students with completed logs awaiting review |
| GET `/api/advisor/students/<placement_id>/logs/` | `?pending=1` (optional) | Logs and progress for one student, with `pending_ids` and `review_snapshot` for bulk approval. The filter limits the visible logs to those awaiting review |
| POST `/api/advisor/students/<placement_id>/approve-all/` | `{"log_ids":[1,2]}` (optional) | Approve selected completed logs that are still pending. Send `review_snapshot` to skip logs edited after the review panel opened. Omitting `log_ids` approves all completed pending logs for the student |
| POST `/api/advisor/logs/<id>/review/` | `{action: approve\|reject, remarks, version}` | Approve or reject a closed pending log. Remarks are required for rejection. Send the log version to guard against stale edits. A decided or stale log returns 409 |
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
