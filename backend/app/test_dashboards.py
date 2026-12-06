"""Tests for the attendance calendar API and the advisor overview API."""
from datetime import timedelta

from django.utils import timezone

from .models import AttendanceCorrection, DailyLog, Milestone
from .tests import BaseCase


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
