# Entity Relationship Diagram (3NF)

```mermaid
erDiagram
    USER ||--o| PLACEMENT : "student has one"
    USER ||--o{ PLACEMENT : "advisor supervises"
    COMPANY ||--o{ PLACEMENT : hosts
    PLACEMENT ||--o{ DAILYLOG : records
    USER ||--o{ MILESTONE : "advisor defines"
    PLACEMENT ||--o{ SUBMISSION : uploads
    MILESTONE ||--o{ SUBMISSION : "is answered by"
    USER ||--o{ DAILYLOG : "reviews (reviewed_by)"
    USER ||--o{ SUBMISSION : "grades (graded_by)"
    USER ||--o{ AUDITLOG : "performs"

    USER { bigint id PK
           string username UK
           string email UK
           string password "PBKDF2-SHA256 + salt"
           string role "student | advisor" }
    COMPANY { bigint id PK
              string name UK
              string address
              string industry }
    PLACEMENT { bigint id PK
                bigint student_id FK,UK
                bigint advisor_id FK
                bigint company_id FK
                int required_hours
                date start_date
                date end_date }
    DAILYLOG { bigint id PK
               bigint placement_id FK
               date log_date "UK with placement_id"
               datetime clock_in
               datetime clock_out
               text tasks
               string status
               bigint reviewed_by_id FK
               datetime reviewed_at
               string remarks }
    MILESTONE { bigint id PK
                bigint advisor_id FK
                string title "UK with advisor_id"
                int week_number
                date due_date
                int max_score }
    SUBMISSION { bigint id PK
                 bigint placement_id FK
                 bigint milestone_id FK "UK with placement_id"
                 string file
                 string original_name
                 int file_size
                 int score
                 string feedback
                 bigint graded_by_id FK }
    AUDITLOG { bigint id PK
               bigint user_id FK
               string username
               string ip_address
               string action
               string method
               string path
               int status_code
               datetime created_at }
```

## Normalization notes
- **1NF** - every column is atomic; no repeating groups (logs and submissions are child rows).
- **2NF** - every non-key attribute depends on the whole key (surrogate PKs; composite natural keys are enforced as unique constraints).
- **3NF** - no transitive dependencies: company data lives in `COMPANY`, not in `PLACEMENT`; advisor/student identity lives in `USER`; milestone rules (due date, max score) live in `MILESTONE`, not in each submission.
- **Derived data is never stored.** Rendered hours are computed with `Sum(clock_out - clock_in)` in the ORM, so they cannot drift out of sync.

## Constraints & indexes
| Table | Constraint / index |
|---|---|
| Placement | CHECK `end_date > start_date`; index (`advisor`,`company`) |
| DailyLog | UNIQUE (`placement`,`log_date`); CHECK `clock_out IS NULL OR clock_out > clock_in`; indexes (`placement`,`status`), (`status`,`log_date`) |
| Milestone | UNIQUE (`advisor`,`title`); index (`advisor`,`week_number`) |
| Submission | UNIQUE (`placement`,`milestone`); index (`score`,`uploaded_at`) |
| AuditLog | indexes on `created_at`, (`action`,`created_at`), (`user`,`created_at`) |
