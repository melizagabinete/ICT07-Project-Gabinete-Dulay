"""Run with:  cd backend && python manage.py test app"""
import shutil
import tempfile
from datetime import date, datetime, time, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from .models import Company, DailyLog, Milestone, Placement, User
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
                                           start_date=today - timedelta(10), end_date=today + timedelta(30))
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

    def test_reject_requires_remarks(self):
        log = self.make_log(1, 8, DailyLog.Status.PENDING)
        r = self.client_a.post(f"/api/advisor/logs/{log.pk}/review/", {"action": "reject"}, content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_risk_filter_and_audit_log(self):
        r = self.client_a.get("/api/advisor/students/?risk=high").json()
        self.assertEqual(len(r["students"]), 1)           # no hours logged, 10 days into the period => idle => high
        self.client_a.get("/reports/advisor/students.csv")
        from .models import AuditLog
        self.assertTrue(AuditLog.objects.filter(action="report_export").exists())
