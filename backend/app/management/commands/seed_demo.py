"""
Seed realistic demo data:  python manage.py seed_demo [--reset]

Creates 2 advisors, 6 students with varied attendance (low / medium / high risk),
daily logs, weekly milestones and a few graded/ungraded PDF submissions.
"""
import random
from datetime import datetime, time, timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from app.models import AttendanceCorrection, Company, DailyLog, Milestone, Placement, Submission, SupervisorReview, User

ADVISOR_PASSWORD = "Advisor@12345"
STUDENT_PASSWORD = "Student@12345"

MIN_PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
           b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")

TASKS = [
    "Configured the staging server and documented the deployment steps.",
    "Fixed responsive layout bugs on the customer portal and tested on mobile.",
    "Wrote SQL queries for the weekly sales report and optimized two slow joins.",
    "Attended the sprint planning meeting and broke down user stories into tasks.",
    "Implemented input validation for the registration form with unit tests.",
    "Helped the support team troubleshoot network printer and VPN issues.",
    "Prepared test cases and executed regression tests for release 2.3.",
    "Built a REST endpoint for inventory lookups and wrote API documentation.",
]

# Mentor order is intentional: Meliza Gabinete is listed first, followed by Ej Faye Dulay.
# These are demo login usernames and placeholder email addresses for local development.
ADVISORS = [
    ("meliza.gabinete", "Meliza", "Gabinete", "meliza.gabinete@example.com"),
    ("ej.faye.dulay", "Ej Faye", "Dulay", "ej.faye.dulay@example.com"),
]
LEGACY_ADVISOR_USERNAMES = ["dr.cruz", "mr.santos"]
# username, first, last, email, company, advisor idx, attendance rate, days since last log, rate of approval
STUDENTS = [
    ("maria", "Maria", "Garcia", "maria@student.edu", "Acme Technologies", 0, 0.95, 0),
    ("juan", "Juan", "Dela Cruz", "juan@student.edu", "Pixel Forge Studio", 0, 0.45, 1),
    ("ana", "Ana", "Reyes", "ana@student.edu", "Northwind Logistics", 0, 0.30, 10),
    ("carlo", "Carlo", "Mendoza", "carlo@student.edu", "Acme Technologies", 0, 0.80, 0),
    ("liza", "Liza", "Ramos", "liza@student.edu", "BrightPath Software", 1, 0.65, 5),
    ("paolo", "Paolo", "Villanueva", "paolo@student.edu", "Northwind Logistics", 1, 0.20, 3),
]


class Command(BaseCommand):
    help = "Seed demo advisors, students, logs, milestones and submissions."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing demo users first.")

    @transaction.atomic
    def handle(self, *args, **opts):
        advisor_names = [a[0] for a in ADVISORS]
        student_names = [s[0] for s in STUDENTS]
        all_demo_names = advisor_names + student_names
        legacy_names = LEGACY_ADVISOR_USERNAMES
        if opts["reset"]:
            # Also remove the previous sample advisor accounts when upgrading an older demo DB.
            AttendanceCorrection.objects.filter(log__placement__student__username__in=student_names).delete()
            SupervisorReview.objects.filter(log__placement__student__username__in=student_names).delete()
            Placement.objects.filter(student__username__in=student_names).delete()
            Milestone.objects.filter(advisor__username__in=advisor_names + legacy_names).delete()
            User.objects.filter(username__in=all_demo_names + legacy_names).delete()
        if User.objects.filter(username__in=advisor_names + legacy_names).exists():
            self.stdout.write(self.style.WARNING("Demo data already exists. Use --reset to rebuild it with the updated mentor names."))
            return

        rng = random.Random(2026)
        today = timezone.localdate()
        start, end = today - timedelta(days=45), today + timedelta(days=75)

        advisors = [User.objects.create_user(u, e, ADVISOR_PASSWORD, first_name=f, last_name=l, role=User.Role.ADVISOR)
                    for u, f, l, e in ADVISORS]

        milestones = {}
        for adv in advisors:
            milestones[adv.pk] = [
                Milestone.objects.create(
                    advisor=adv, title=f"Weekly Report {w}", week_number=w, due_date=start + timedelta(days=7 * w),
                    description="Summary of tasks, learnings and challenges for the week (PDF).", max_score=100)
                for w in range(1, 9)
            ]

        for idx, (uname, first, last, email, company, adv_i, attend, idle) in enumerate(STUDENTS):
            user = User.objects.create_user(uname, email, STUDENT_PASSWORD, first_name=first, last_name=last, role=User.Role.STUDENT)
            comp, _ = Company.objects.get_or_create(name=company, defaults={"industry": "Information Technology"})
            placement = Placement.objects.create(student=user, advisor=advisors[adv_i], company=comp,
                                                 required_hours=480, start_date=start, end_date=end, is_approved=True)
            self._logs(placement, advisors[adv_i], rng, today, start, attend, idle)
            self._submissions(placement, advisors[adv_i], milestones[advisors[adv_i].pk], rng, idx)

        self.stdout.write(self.style.SUCCESS("Demo data created."))
        self.stdout.write(f"  Advisors (in display/seed order; password {ADVISOR_PASSWORD}): " + ", ".join(f"{a[1]} {a[2]} [{a[0]}]" for a in ADVISORS))
        self.stdout.write(f"  Students  (password {STUDENT_PASSWORD}): " + ", ".join(s[0] for s in STUDENTS))

    def _logs(self, placement, advisor, rng, today, start, attend, idle):
        last_day = today - timedelta(days=idle)
        day, created = start, []
        while day <= last_day:
            if day.weekday() < 5 and rng.random() < attend:
                cin = timezone.make_aware(datetime.combine(day, time(8, 0))) + timedelta(minutes=rng.randint(-10, 25))
                cout = cin + timedelta(hours=8, minutes=rng.randint(-20, 30))
                created.append(DailyLog(placement=placement, log_date=day, clock_in=cin, clock_out=cout,
                                        tasks=rng.choice(TASKS), status=DailyLog.Status.APPROVED,
                                        reviewed_by=advisor, reviewed_at=cout + timedelta(hours=3)))
            day += timedelta(days=1)
        for log in created[-2:]:                      # newest two still await review
            log.status, log.reviewed_by, log.reviewed_at = DailyLog.Status.PENDING, None, None
        if len(created) > 6:                          # one rejected log for realism
            r = created[3]
            r.status, r.remarks = DailyLog.Status.REJECTED, "Please describe your tasks in more detail."
        DailyLog.objects.bulk_create(created)

    def _submissions(self, placement, advisor, milestones, rng, idx):
        for m in milestones[: 3 + idx % 3]:
            sub = Submission(placement=placement, milestone=m, original_name=f"week{m.week_number}_report.pdf", file_size=len(MIN_PDF))
            sub.file.save("report.pdf", ContentFile(MIN_PDF), save=False)
            if m.week_number <= 2:
                sub.score, sub.feedback = rng.randint(78, 98), "Good detail. Keep linking tasks to learning outcomes."
                sub.graded_by, sub.graded_at = advisor, timezone.now()
            sub.save()
