from django.urls import path

from .views import advisor, public, reports, student, workflows

urlpatterns = [
    # ---- public pages
    path("", public.landing, name="landing"),
    path("login/", public.login_view, name="login"),
    path("signup/", public.signup_view, name="signup"),
    path("logout/", public.logout_view, name="logout"),
    path("dashboard/", public.dashboard_redirect, name="dashboard"),

    # ---- student trainee
    path("student/", student.dashboard, name="student_dashboard"),
    path("api/student/summary/", student.api_summary, name="api_student_summary"),
    path("api/student/clock-in/", student.api_clock_in, name="api_student_clock_in"),
    path("api/student/clock-out/", student.api_clock_out, name="api_student_clock_out"),
    path("api/student/logs/", student.api_logs, name="api_student_logs"),
    path("api/student/logs/<int:pk>/", student.api_log_detail, name="api_student_log_detail"),
    path("api/student/milestones/", student.api_milestones, name="api_student_milestones"),
    path("api/student/submissions/", student.api_submit, name="api_student_submit"),
    path("api/student/chart/", student.api_chart, name="api_student_chart"),
    path("api/student/calendar/", student.api_calendar, name="api_student_calendar"),

    # ---- faculty advisor / industry mentor
    path("advisor/", advisor.dashboard, name="advisor_dashboard"),
    path("api/advisor/summary/", advisor.api_summary, name="api_advisor_summary"),
    path("api/advisor/students/", advisor.api_students, name="api_advisor_students"),
    path("api/advisor/students/<int:pk>/logs/", advisor.api_student_logs, name="api_advisor_student_logs"),
    path("api/advisor/students/<int:pk>/approve-all/", advisor.api_approve_all, name="api_advisor_approve_all"),
    path("api/advisor/logs/<int:pk>/review/", advisor.api_review_log, name="api_advisor_review_log"),
    path("api/advisor/submissions/", advisor.api_submissions, name="api_advisor_submissions"),
    path("api/advisor/submissions/<int:pk>/grade/", advisor.api_grade, name="api_advisor_grade"),
    path("api/advisor/milestones/", advisor.api_milestones, name="api_advisor_milestones"),
    path("api/advisor/milestones/<int:pk>/", advisor.api_milestone_delete, name="api_advisor_milestone_delete"),
    path("api/advisor/chart/", advisor.api_chart, name="api_advisor_chart"),
    path("api/advisor/overview/", advisor.api_overview, name="api_advisor_overview"),

    path("student/corrections/", workflows.student_corrections, name="student_corrections"),
    path("student/corrections/<int:pk>/", workflows.request_correction, name="request_correction"),
    path("student/reminders/", workflows.student_alerts, name="student_alerts"),
    path("advisor/corrections/", workflows.advisor_corrections, name="advisor_corrections"),
    path("advisor/corrections/<int:pk>/", workflows.decide_correction, name="decide_correction"),
    path("advisor/alerts/", workflows.advisor_alerts, name="advisor_alerts"),
    path("coordinator/", workflows.coordinator_dashboard, name="coordinator_dashboard"),
    path("coordinator/placements/<int:pk>/", workflows.coordinator_placement, name="coordinator_placement"),
    path("accept-supervisor-invite/<slug:token>/", workflows.accept_supervisor_invite, name="accept_supervisor_invite"),
    path("supervisor/", workflows.supervisor_dashboard, name="supervisor_dashboard"),
    path("supervisor/placements/<int:pk>/", workflows.supervisor_placement, name="supervisor_placement"),
    path("supervisor/logs/<int:pk>/review/", workflows.supervisor_review, name="supervisor_review"),

    # ---- reporting engine (extra credit)
    path("reports/advisor/students.csv", reports.advisor_students_csv, name="report_advisor_csv"),
    path("reports/advisor/students.pdf", reports.advisor_students_pdf, name="report_advisor_pdf"),
    path("reports/student/logs.csv", reports.student_logs_csv, name="report_student_csv"),
    path("reports/student/time-record.pdf", reports.student_report_pdf, name="report_student_pdf"),

    # ---- permission-checked file download
    path("files/submissions/<int:pk>/", reports.submission_file, name="submission_file"),
]
