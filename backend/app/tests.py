"""Run with:  cd backend && python manage.py test app"""
import shutil
import tempfile
from datetime import date, datetime, time, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from .models import AttendanceCorrection, Company, DailyLog, Milestone, Placement, Submission, SupervisorReview, User
from .risk import risk_for

TMP_MEDIA = tempfile.mkdtemp()
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


class RiskTests(SimpleTestCase):
    def test_levels(self):
        today = date(2026, 12, 3)
        start, end = today - timedelta(45), today + timedelta(75)
        self.assertEqual(risk_for(480, 480, start, end, today, today), "completed")
        self.assertEqual(risk_for(480, 250, start, end, today, today), "low")
        self.assertEqual(risk_for(480, 100, start, end, today, today), "medium")
        self.assertEqual(risk_for(480, 40, start, end, today, today), "high")
        self.assertEqual(risk_for(480, 250, start, end, today - timedelta(8), today), "high")


@override_settings(MEDIA_ROOT=TMP_MEDIA, RATE_LIMIT_PER_MIN=10_000, AUTH_RATE_LIMIT_PER_MIN=10_000)
class BaseCase(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP_MEDIA, ignore_errors=True)

    def setUp(self):
        today = timezone.localdate()
        self.adv = User.objects.create_user("adv1", "a1@x.com", "Pass#12345x", role=User.Role.ADVISOR, first_name="Ada", last_name="One")
        self.adv2 = User.objects.create_user("adv2", "a2@x.com", "Pass#12345x", role=User.Role.ADVISOR)
        self.stu = User.objects.create_user("stu1", "s1@x.com", "Pass#12345x", role=User.Role.STUDENT)
        self.co = Company.objects.create(name="Acme")
        self.pl = Placement.objects.create(student=self.stu, advisor=self.adv, company=self.co, required_hours=100,
                                           start_date=today - timedelta(10), end_date=today + timedelta(30), is_approved=True)
        self.client_s, self.client_a, self.client_a2 = Client(), Client(), Client()
        self.client_s.force_login(self.stu)
        self.client_a.force_login(self.adv)
        self.client_a2.force_login(self.adv2)

    def make_log(self, days_ago, hours, status=DailyLog.Status.APPROVED):
        d = timezone.localdate() - timedelta(days=days_ago)
        cin = timezone.make_aware(datetime.combine(d, time(8, 0)))
        return DailyLog.objects.create(placement=self.pl, log_date=d, clock_in=cin, clock_out=cin + timedelta(hours=hours),
                                       tasks="Did some work today", status=status)


class AccessControlTests(BaseCase):
    def test_landing_shows_auth_links_only_to_anonymous_users(self):
        anonymous_response = Client().get("/")
        self.assertContains(anonymous_response, 'href="/login/"')
        self.assertContains(anonymous_response, 'href="/signup/"')

        authenticated_response = self.client_a.get("/")
        self.assertContains(authenticated_response, 'href="/dashboard/"')
        self.assertContains(authenticated_response, "Log out")
        self.assertNotContains(authenticated_response, 'href="/login/"')
        self.assertNotContains(authenticated_response, 'href="/signup/"')

    def test_anonymous_is_redirected(self):
        r = Client().get("/student/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/login/", r["Location"])

    def test_anonymous_api_gets_401(self):
        self.assertEqual(Client().get("/api/student/summary/").status_code, 401)

    def test_wrong_role_gets_403(self):
        self.assertEqual(self.client_s.get("/advisor/").status_code, 403)
        self.assertEqual(self.client_a.get("/student/").status_code, 403)
        self.assertEqual(self.client_a.get("/api/student/summary/").status_code, 403)
        self.assertEqual(self.client_s.get("/api/advisor/students/").status_code, 403)

    def test_csrf_enforced_on_unsafe_methods(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.stu)
        self.assertEqual(c.post("/api/student/clock-in/").status_code, 403)

    def test_passwords_are_hashed(self):
        self.assertTrue(self.stu.password.startswith("pbkdf2_sha256$"))


class StudentFlowTests(BaseCase):
    def test_clock_in_out_and_hours(self):
        self.assertEqual(self.client_s.post("/api/student/clock-in/").status_code, 200)
        self.assertEqual(self.client_s.post("/api/student/clock-in/").status_code, 409)       # once per day
        short = self.client_s.post("/api/student/clock-out/", {"tasks": "short"}, content_type="application/json")
        self.assertEqual(short.status_code, 400)                                               # server-side validation
        ok = self.client_s.post("/api/student/clock-out/", {"tasks": "Worked on the API module today"}, content_type="application/json")
        self.assertEqual(ok.status_code, 200)

    def test_orm_hour_aggregation(self):
        self.make_log(1, 8)
        self.make_log(2, 4)
        self.make_log(3, 6, DailyLog.Status.PENDING)
        s = self.client_s.get("/api/student/summary/").json()["summary"]
        self.assertEqual(s["approved"], 12.0)
        self.assertEqual(s["pending"], 6.0)
        self.assertEqual(s["percent"], 12.0)

    def test_cannot_touch_approved_log(self):
        log = self.make_log(1, 8)
        self.assertEqual(self.client_s.delete(f"/api/student/logs/{log.pk}/").status_code, 409)


class UploadTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.ms = Milestone.objects.create(advisor=self.adv, title="W1", week_number=1, due_date=timezone.localdate() + timedelta(7))

    def post(self, f):
        return self.client_s.post("/api/student/submissions/", {"milestone_id": self.ms.pk, "file": f})

    def test_valid_pdf(self):
        self.assertEqual(self.post(SimpleUploadedFile("r.pdf", PDF, content_type="application/pdf")).status_code, 200)

    def test_rejects_wrong_mime(self):
        self.assertEqual(self.post(SimpleUploadedFile("r.pdf", PDF, content_type="text/html")).status_code, 400)

    def test_rejects_fake_pdf_content(self):
        self.assertEqual(self.post(SimpleUploadedFile("r.pdf", b"<script>alert(1)</script>", content_type="application/pdf")).status_code, 400)

    def test_rejects_wrong_extension(self):
        self.assertEqual(self.post(SimpleUploadedFile("r.exe", PDF, content_type="application/pdf")).status_code, 400)

    @override_settings(MAX_UPLOAD_SIZE_MB=1)
    def test_rejects_oversize(self):
        big = PDF + b"0" * (1024 * 1024 + 1)
        self.assertEqual(self.post(SimpleUploadedFile("r.pdf", big, content_type="application/pdf")).status_code, 400)

    def test_file_download_is_permission_checked(self):
        self.post(SimpleUploadedFile("r.pdf", PDF, content_type="application/pdf"))
        sub_id = self.pl.submissions.first().pk
        self.assertEqual(self.client_s.get(f"/files/submissions/{sub_id}/").status_code, 200)
        self.assertEqual(self.client_a.get(f"/files/submissions/{sub_id}/").status_code, 200)
        self.assertEqual(self.client_a2.get(f"/files/submissions/{sub_id}/").status_code, 403)


class AdvisorScopeTests(BaseCase):
    def test_advisor_cannot_review_other_advisors_student(self):
        log = self.make_log(1, 8, DailyLog.Status.PENDING)
        r = self.client_a2.post(f"/api/advisor/logs/{log.pk}/review/", {"action": "approve"}, content_type="application/json")
        self.assertEqual(r.status_code, 404)
        r = self.client_a.post(f"/api/advisor/logs/{log.pk}/review/", {"action": "approve"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)

    def test_approved_log_cannot_be_reviewed_again(self):
        log = self.make_log(1, 8)
        url = f"/api/advisor/logs/{log.pk}/review/"
        for action in ("approve", "reject"):
            response = self.client_a.post(url, {"action": action, "remarks": "Decision change"}, content_type="application/json")
            self.assertEqual(response.status_code, 409)
        log.refresh_from_db()
        self.assertEqual(log.status, DailyLog.Status.APPROVED)
        self.assertEqual(log.remarks, "")

    def test_rejected_log_must_be_revised_before_another_review(self):
        log = self.make_log(1, 8, DailyLog.Status.PENDING)
        review_url = f"/api/advisor/logs/{log.pk}/review/"
        original = log.updated_at.isoformat()
        response = self.client_a.post(
            review_url, {"action": "reject", "remarks": "Add details.", "version": original}, content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        rejected_version = response.json()["log"]["version"]
        response = self.client_a.post(review_url, {"action": "approve"}, content_type="application/json")
        self.assertEqual(response.status_code, 409)
        response = self.client_s.patch(
            f"/api/student/logs/{log.pk}/", {"tasks": log.tasks}, content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        response = self.client_s.patch(
            f"/api/student/logs/{log.pk}/", {"tasks": "Added details about completed tasks."}, content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        revised = response.json()["log"]
        self.assertEqual(revised["status"], DailyLog.Status.PENDING)
        self.assertIsNone(revised["reviewed_at"])
        response = self.client_a.post(
            review_url, {"action": "approve", "version": rejected_version}, content_type="application/json",
        )
        self.assertEqual(response.status_code, 409)
        response = self.client_a.post(
            review_url, {"action": "approve", "version": revised["version"]}, content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["log"]["status"], DailyLog.Status.APPROVED)

    def test_reject_requires_remarks(self):
        log = self.make_log(1, 8, DailyLog.Status.PENDING)
        r = self.client_a.post(f"/api/advisor/logs/{log.pk}/review/", {"action": "reject"}, content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_pending_queue_only_includes_completed_pending_logs(self):
        approved = self.make_log(1, 8)
        open_log = self.make_log(2, 8, DailyLog.Status.PENDING)
        open_log.clock_out = None
        open_log.save(update_fields=["clock_out"])

        students_url = "/api/advisor/students/?pending=1"
        self.assertEqual(self.client_a.get(students_url).json()["students"], [])
        pending = self.make_log(3, 8, DailyLog.Status.PENDING)
        students = self.client_a.get(students_url).json()["students"]
        self.assertEqual([row["id"] for row in students], [self.pl.pk])

        logs_url = f"/api/advisor/students/{self.pl.pk}/logs/"
        result = self.client_a.get(logs_url + "?pending=1").json()
        self.assertEqual(result["pending_ids"], [pending.pk])
        self.assertEqual([log["id"] for log in result["logs"]], [pending.pk])
        self.assertIn(approved.pk, [log["id"] for log in self.client_a.get(logs_url).json()["logs"]])

    def test_bulk_approval_skips_logs_revised_after_modal_load(self):
        log = self.make_log(1, 8, DailyLog.Status.PENDING)
        base = f"/api/advisor/students/{self.pl.pk}/"
        review = self.client_a.get(base + "logs/").json()
        result = self.client_s.patch(
            f"/api/student/logs/{log.pk}/", {"tasks": "Revised after the advisor opened the logs."},
            content_type="application/json",
        )
        self.assertEqual(result.status_code, 200)
        result = self.client_a.post(
            base + "approve-all/",
            {"log_ids": review["pending_ids"], "review_snapshot": review["review_snapshot"]},
            content_type="application/json",
        )
        self.assertEqual(result.json()["approved"], 0)
        log.refresh_from_db()
        self.assertEqual(log.status, DailyLog.Status.PENDING)

    def test_bulk_approval_only_updates_confirmed_pending_logs(self):
        selected = self.make_log(1, 8, DailyLog.Status.PENDING)
        later = self.make_log(2, 8, DailyLog.Status.PENDING)
        rejected = self.make_log(3, 8, DailyLog.Status.REJECTED)
        url = f"/api/advisor/students/{self.pl.pk}/approve-all/"
        body = {"log_ids": [selected.pk, rejected.pk]}
        self.assertEqual(self.client_a2.post(url, body, content_type="application/json").status_code, 404)
        self.assertEqual(self.client_a.post(url, body, content_type="application/json").json()["approved"], 1)
        self.assertEqual(self.client_a.post(url, body, content_type="application/json").json()["approved"], 0)

        selected.refresh_from_db()
        later.refresh_from_db()
        rejected.refresh_from_db()
        self.assertEqual(selected.status, DailyLog.Status.APPROVED)
        self.assertEqual(later.status, DailyLog.Status.PENDING)
        self.assertEqual(rejected.status, DailyLog.Status.REJECTED)

    def test_risk_filter_and_audit_log(self):
        r = self.client_a.get("/api/advisor/students/?risk=high").json()
        self.assertEqual(len(r["students"]), 1)           # no hours logged, 10 days into the period => idle => high
        self.client_a.get("/reports/advisor/students.csv")
        from .models import AuditLog
        self.assertTrue(AuditLog.objects.filter(action="report_export").exists())


class PlacementWorkflowTests(BaseCase):
    def correction_data(self, log, hours=7):
        return {
            "version": log.updated_at.isoformat(), "proposed_in": log.clock_in.isoformat(),
            "proposed_out": (log.clock_in + timedelta(hours=hours)).isoformat(),
            "reason": "I forgot to clock out before leaving.",
            "tasks": "Completed the assigned internship tasks.",
        }

    def test_missed_clock_out_is_approved_and_original_time_is_kept(self):
        log = self.make_log(1, 8, DailyLog.Status.PENDING)
        log.clock_out = None
        log.save()
        url = f"/student/corrections/{log.pk}/"
        self.assertContains(self.client_s.get(url), "Request attendance correction")
        data = self.correction_data(log)
        self.assertRedirects(self.client_s.post(url, data), "/student/corrections/")
        self.assertEqual(self.client_s.post(url, data).status_code, 200)
        correction = log.corrections.get()
        self.assertIsNone(correction.original_out)
        review = f"/advisor/corrections/{correction.pk}/"
        self.assertEqual(self.client_a2.get(review).status_code, 404)
        self.assertContains(self.client_a.get(review), "No clock-out")
        self.assertRedirects(self.client_a.post(review, {"action": "approve"}), "/advisor/corrections/")
        log.refresh_from_db()
        correction.refresh_from_db()
        self.assertIsNone(correction.original_out)
        self.assertEqual(correction.original_in, log.clock_in)
        self.assertEqual(correction.status, AttendanceCorrection.Status.APPROVED)
        self.assertEqual(log.status, DailyLog.Status.APPROVED)
        self.assertEqual(log.hours, 7)
        self.assertContains(self.client_s.get("/student/corrections/"), "Corrected time")

    def test_older_open_log_requires_a_correction(self):
        log = self.make_log(2, 8, DailyLog.Status.PENDING)
        log.clock_out = None
        log.save()
        response = self.client_s.post(
            "/api/student/clock-out/", {"tasks": "Completed the internship tasks."}, content_type="application/json",
        )
        self.assertEqual(response.status_code, 409)
        log.refresh_from_db()
        self.assertIsNone(log.clock_out)

    def test_stale_correction_does_not_overwrite_newer_log(self):
        log = self.make_log(1, 8)
        self.client_s.post(f"/student/corrections/{log.pk}/", self.correction_data(log))
        correction = log.corrections.get()
        log.tasks = "Updated by a separate attendance review."
        log.save()
        self.client_a.post(f"/advisor/corrections/{correction.pk}/", {"action": "approve"})
        correction.refresh_from_db()
        log.refresh_from_db()
        self.assertEqual(correction.status, AttendanceCorrection.Status.STALE)
        self.assertEqual(log.hours, 8)
        self.assertEqual(log.tasks, "Updated by a separate attendance review.")

    def test_coordinator_approval_unlocks_attendance_and_assigns_invited_supervisor(self):
        self.pl.is_approved = False
        self.pl.save(update_fields=["is_approved"])
        self.assertContains(self.client_s.get("/student/"), "Placement awaiting approval")
        self.assertEqual(self.client_s.post("/api/student/clock-in/").status_code, 409)
        url = f"/coordinator/placements/{self.pl.pk}/"
        self.assertEqual(self.client_a.get(url).status_code, 403)

        coordinator = User.objects.create_user("schoolops", "ops@test.example", "LongPass@123", role=User.Role.COORDINATOR)
        ops = Client()
        ops.force_login(coordinator)
        self.assertContains(ops.get("/coordinator/"), "Awaiting approval")
        approval = {"action": "approve", "required_hours": 120, "start_date": self.pl.start_date, "end_date": self.pl.end_date}
        self.assertRedirects(ops.post(url, approval), url)
        self.pl.refresh_from_db()
        self.assertTrue(self.pl.is_approved)
        self.assertEqual(self.pl.required_hours, 120)
        self.assertEqual(self.client_s.post("/api/student/clock-in/").status_code, 200)

        result = ops.post(url, {"action": "invite", "email": "mentor@test.example"})
        token = result.context["invite_url"].rsplit("/", 2)[-2]
        invite_path = f"/accept-supervisor-invite/{token}/"
        self.assertNotEqual(self.pl.supervisor_invitation.token_digest, token)
        self.assertEqual(self.client_s.post(invite_path).status_code, 403)
        mentor = Client()
        invitation_page = mentor.get(invite_path)
        self.assertContains(invitation_page, "Company supervisor invitation")
        self.assertEqual(invitation_page["Referrer-Policy"], "same-origin")
        signup = {
            "username": "company.mentor", "first_name": "Company", "last_name": "Mentor",
            "password1": "Hq!N4m7&rJ3u", "password2": "Hq!N4m7&rJ3u",
        }
        self.assertRedirects(mentor.post(invite_path, signup), "/supervisor/")
        self.assertEqual(Client().get(invite_path).status_code, 404)
        self.pl.refresh_from_db()
        self.assertEqual(self.pl.supervisor.role, User.Role.SUPERVISOR)

        log = self.make_log(1, 8, DailyLog.Status.PENDING)
        review = f"/supervisor/logs/{log.pk}/review/"
        self.assertContains(mentor.get(review), "Review trainee work")
        values = {"version": log.updated_at.isoformat(), "recommendation": "confirmed", "note": "Work confirmed on site."}
        self.assertRedirects(mentor.post(review, values), f"/supervisor/placements/{self.pl.pk}/")
        mentor.post(review, values)
        self.assertEqual(SupervisorReview.objects.filter(log=log).count(), 1)
        self.assertEqual(log.status, DailyLog.Status.PENDING)
        self.assertEqual(mentor.get("/api/advisor/summary/").status_code, 403)
        outsider = User.objects.create_user("outside", "outside@test.example", role=User.Role.SUPERVISOR)
        other = Client()
        other.force_login(outsider)
        self.assertEqual(other.get(review).status_code, 404)
        advisor_logs = self.client_a.get(f"/api/advisor/students/{self.pl.pk}/logs/").json()["logs"]
        self.assertEqual(advisor_logs[-1]["supervisor_reviews"][0]["note"], "Work confirmed on site.")
        self.assertRedirects(ops.post(url, {"action": "remove"}), url)
        self.assertEqual(mentor.get(review).status_code, 404)

    def test_deadline_reminders_and_advisor_escalation(self):
        today = timezone.localdate()
        due = Milestone.objects.create(advisor=self.adv, title="Due soon", week_number=1, due_date=today + timedelta(days=2))
        Milestone.objects.create(advisor=self.adv, title="Past deadline", week_number=2, due_date=today - timedelta(days=1))
        Milestone.objects.create(advisor=self.adv, title="Later milestone", week_number=3, due_date=today + timedelta(days=4))
        Milestone.objects.create(advisor=self.adv2, title="Other cohort", week_number=1, due_date=today - timedelta(days=1))
        page = self.client_s.get("/student/reminders/")
        self.assertContains(page, "Due soon")
        self.assertContains(page, "Past deadline")
        self.assertNotContains(page, "Later milestone")
        page = self.client_a.get("/advisor/alerts/")
        self.assertContains(page, "Past deadline")
        self.assertContains(page, self.stu.display_name)
        self.assertNotContains(page, "Other cohort")
        self.assertGreater(self.client_a.get("/api/advisor/summary/").json()["alerts"], 0)
        Submission.objects.create(milestone=due, placement=self.pl, file="submitted.pdf", original_name="submitted.pdf", file_size=10)
        self.assertNotContains(self.client_s.get("/student/reminders/"), "Due soon</h3>")
