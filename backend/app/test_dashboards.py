"""Tests for the attendance calendar API and the advisor overview API."""
from datetime import date, timedelta

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from .models import DailyLog, Milestone, Submission
from .tests import PDF, BaseCase


class CalendarTests(BaseCase):
    def test_calendar_returns_state_per_day(self):
        self.make_log(1, 8, DailyLog.Status.APPROVED)
        self.make_log(2, 8, DailyLog.Status.PENDING)
        self.make_log(3, 8, DailyLog.Status.REJECTED)
        month = (timezone.localdate() - timedelta(days=1)).strftime("%Y-%m")
        data = self.client_s.get(f"/api/student/calendar/?month={month}").json()["calendar"]
        self.assertEqual(data["month"], month)
        states = {d["state"] for d in data["days"]}
        self.assertTrue(states <= {"approved", "pending", "rejected", "open"})
        self.assertIn("start", data)
        self.assertIn("end", data)

    def test_open_log_is_reported_as_open(self):
        today = timezone.localdate()
        DailyLog.objects.create(placement=self.pl, log_date=today, clock_in=timezone.now() - timedelta(hours=1))
        data = self.client_s.get("/api/student/calendar/").json()["calendar"]
        self.assertEqual(data["open_date"], today.isoformat())
        self.assertEqual([d["state"] for d in data["days"] if d["date"] == today.isoformat()], ["open"])

    def test_bad_month_is_rejected(self):
        for bad in ("2026-13", "abc", "2026"):
            self.assertEqual(self.client_s.get(f"/api/student/calendar/?month={bad}").status_code, 400)

    def test_advisor_cannot_use_student_calendar(self):
        self.assertEqual(self.client_a.get("/api/student/calendar/").status_code, 403)


class AdvisorOverviewTests(BaseCase):
    def test_overview_shape_and_reasons(self):
        self.make_log(1, 8, DailyLog.Status.PENDING)
        self.make_log(2, 8, DailyLog.Status.APPROVED)
        Milestone.objects.create(advisor=self.adv, title="Week 1", week_number=1,
                                 due_date=timezone.localdate() - timedelta(days=2))
        data = self.client_a.get("/api/advisor/overview/").json()
        self.assertTrue(data["ok"])
        row = data["attention"][0]
        self.assertEqual(row["pending_logs"], 1)
        self.assertEqual(row["overdue_reports"], 1)
        self.assertTrue(any("overdue" in r for r in row["reasons"]))
        self.assertEqual(data["ranking"][0]["rank"], 1)
        self.assertEqual(data["ranking"][0]["approved"], 8.0)
        self.assertEqual(data["activity"][0]["placement_id"], self.pl.pk)

    def test_summary_counts_overdue_reports(self):
        Milestone.objects.create(advisor=self.adv, title="Week 1", week_number=1,
                                 due_date=timezone.localdate() - timedelta(days=1))
        d = self.client_a.get("/api/advisor/summary/").json()
        self.assertEqual(d["overdue_reports"], 1)

    def test_other_advisor_sees_nothing(self):
        self.make_log(1, 8, DailyLog.Status.PENDING)
        data = self.client_a2.get("/api/advisor/overview/").json()
        self.assertEqual((data["attention"], data["ranking"], data["activity"]), ([], [], []))

    def test_student_cannot_open_overview(self):
        self.assertEqual(self.client_s.get("/api/advisor/overview/").status_code, 403)

    def test_dashboards_render(self):
        self.assertContains(self.client_s.get("/student/"), "cal-grid")
        self.assertContains(self.client_a.get("/advisor/"), "ov-attention")


class PlacementMilestoneTests(BaseCase):
    def test_late_start_filters_dashboard_alerts_and_uploads(self):
        self.pl.start_date = date(2026, 12, 6)
        self.pl.end_date = date(2027, 1, 6)
        self.pl.save(update_fields=["start_date", "end_date"])

        def milestone(title, due, advisor=None):
            return Milestone.objects.create(advisor=advisor or self.adv, title=title, week_number=1, due_date=due)

        october = milestone("October deadline", date(2026, 10, 30))
        history = milestone("October submission history", date(2026, 10, 31))
        due_on_start = milestone("Due on the placement start date", self.pl.start_date)
        due_today = milestone("Due today", date(2026, 12, 7))
        due_soon = milestone("Due in three days", date(2026, 12, 10))
        due_on_end = milestone("Due on the placement end date", self.pl.end_date)
        outside = milestone("After placement", date(2027, 1, 7))
        other_cohort = milestone("Other advisor", date(2026, 12, 7), self.adv2)
        Submission.objects.create(
            placement=self.pl, milestone=history, file="history.pdf",
            original_name="history.pdf", file_size=10,
        )

        with patch("django.utils.timezone.localdate", return_value=date(2026, 12, 7)):
            reports = self.client_s.get("/api/student/milestones/").json()["milestones"]
            by_id = {report["id"]: report for report in reports}
            self.assertEqual(set(by_id), {history.pk, due_on_start.pk, due_today.pk, due_soon.pk, due_on_end.pk})
            self.assertFalse(by_id[history.pk]["can_upload"])
            self.assertIsNotNone(by_id[history.pk]["submission"])
            self.assertFalse(by_id[history.pk]["reminder"])
            self.assertTrue(by_id[due_on_start.pk]["overdue"])
            self.assertFalse(by_id[due_today.pk]["overdue"])
            self.assertTrue(by_id[due_soon.pk]["reminder"])
            self.assertFalse(by_id[due_on_end.pk]["reminder"])
            self.assertTrue(by_id[due_on_end.pk]["can_upload"])

            reminders = self.client_s.get("/student/reminders/")
            self.assertContains(reminders, due_soon.title)
            self.assertNotContains(reminders, october.title)
            self.assertNotContains(reminders, due_on_end.title)
            alerts = self.client_a.get("/advisor/alerts/")
            self.assertContains(alerts, due_on_start.title)
            self.assertNotContains(alerts, october.title)
            self.assertEqual(self.client_a.get("/api/advisor/summary/").json()["overdue_reports"], 1)
            overview = self.client_a.get("/api/advisor/overview/").json()
            self.assertEqual(overview["attention"][0]["overdue_reports"], 1)

        for unavailable in (october, history, outside, other_cohort):
            with self.subTest(milestone=unavailable.title):
                response = self.client_s.post("/api/student/submissions/", {
                    "milestone_id": unavailable.pk,
                    "file": SimpleUploadedFile("report.pdf", PDF, content_type="application/pdf"),
                })
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.pl.submissions.count(), 1)

    def test_completed_hours_still_show_missing_report_to_advisor(self):
        self.pl.required_hours = 8
        self.pl.save(update_fields=["required_hours"])
        self.make_log(1, 8)
        Milestone.objects.create(
            advisor=self.adv, title="Still required", week_number=1,
            due_date=timezone.localdate() - timedelta(days=1),
        )
        attention = self.client_a.get("/api/advisor/overview/").json()["attention"]
        self.assertEqual([(row["risk"], row["overdue_reports"]) for row in attention], [("completed", 1)])
