"""
Relational schema (Third Normal Form).

User -< Placement >- Company          (a placement joins one student, one advisor, one company)
Placement -< DailyLog                 (one attendance + task log per student per day)
User(advisor) -< Milestone            (advisor-defined weekly report requirements)
Placement -< Submission >- Milestone  (one uploaded PDF per student per milestone)
User -< AuditLog                      (security / administrative activity trail)

No column depends on anything other than its table's key: company details live in
Company, hours are *derived* by ORM aggregation (never stored), and review/grade
data is attached to the row it describes.
"""
import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q


class User(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "student", "Student Trainee"
        ADVISOR = "advisor", "Faculty Advisor"
        SUPERVISOR = "supervisor", "Company Supervisor"
        COORDINATOR = "school_ops", "School Coordinator"

    email = models.EmailField("email address", unique=True)
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STUDENT, db_index=True)

    @property
    def is_student(self):
        return self.role == self.Role.STUDENT

    @property
    def is_advisor(self):
        return self.role == self.Role.ADVISOR

    @property
    def display_name(self):
        return self.get_full_name().strip() or self.username


class Company(models.Model):
    name = models.CharField(max_length=150, unique=True)
    address = models.CharField(max_length=255, blank=True)
    industry = models.CharField(max_length=100, blank=True)

    class Meta:
        verbose_name_plural = "companies"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Placement(models.Model):
    student = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="placement",
        limit_choices_to={"role": "student"},
    )
    advisor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="advisees",
        limit_choices_to={"role": "advisor"},
    )
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="placements")
    supervisor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="supervised_placements", limit_choices_to={"role": "supervisor"},
    )
    is_approved = models.BooleanField(default=False, db_index=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="approved_placements",
    )
    required_hours = models.PositiveIntegerField(
        default=480, validators=[MinValueValidator(1), MaxValueValidator(2000)]
    )
    start_date = models.DateField()
    end_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(check=Q(end_date__gt=F("start_date")), name="placement_end_after_start"),
        ]
        indexes = [models.Index(fields=["advisor", "company"], name="placement_adv_co_idx")]

    def __str__(self):
        return f"{self.student.display_name} @ {self.company}"


class DailyLog(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    placement = models.ForeignKey(Placement, on_delete=models.CASCADE, related_name="logs")
    log_date = models.DateField()
    clock_in = models.DateTimeField()
    clock_out = models.DateTimeField(null=True, blank=True)
    tasks = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_logs"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    remarks = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-log_date"]
        constraints = [
            models.UniqueConstraint(fields=["placement", "log_date"], name="uniq_log_per_placement_day"),
            models.CheckConstraint(
                check=Q(clock_out__isnull=True) | Q(clock_out__gt=F("clock_in")), name="log_out_after_in"
            ),
        ]
        indexes = [
            models.Index(fields=["placement", "status"], name="log_placement_status_idx"),
            models.Index(fields=["status", "log_date"], name="log_status_date_idx"),
        ]

    @property
    def duration(self):
        return (self.clock_out - self.clock_in) if self.clock_out else None

    @property
    def hours(self):
        d = self.duration
        return round(d.total_seconds() / 3600, 2) if d else 0.0


class AttendanceCorrection(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        STALE = "stale", "Log changed"

    log = models.ForeignKey(DailyLog, on_delete=models.PROTECT, related_name="corrections")
    original_in = models.DateTimeField()
    original_out = models.DateTimeField(null=True)
    original_status = models.CharField(max_length=10, choices=DailyLog.Status.choices)
    original_version = models.DateTimeField()
    original_tasks = models.TextField(blank=True)
    proposed_in = models.DateTimeField()
    proposed_out = models.DateTimeField()
    tasks = models.TextField()
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    decision_note = models.CharField(max_length=500, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="decided_corrections",
    )
    decided_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["log"], condition=Q(status="pending"), name="unique_pending_correction"),
            models.CheckConstraint(check=Q(proposed_out__gt=F("proposed_in")), name="correction_out_after_in"),
        ]


class SupervisorInvitation(models.Model):
    placement = models.OneToOneField(Placement, on_delete=models.CASCADE, related_name="supervisor_invitation")
    email = models.EmailField()
    token_digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class SupervisorReview(models.Model):
    class Recommendation(models.TextChoices):
        CONFIRMED = "confirmed", "Work confirmed"
        FOLLOW_UP = "follow_up", "Needs follow-up"

    log = models.ForeignKey(DailyLog, on_delete=models.PROTECT, related_name="supervisor_reviews")
    supervisor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    log_version = models.DateTimeField()
    recommendation = models.CharField(max_length=12, choices=Recommendation.choices)
    note = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["log", "supervisor", "log_version"], name="unique_supervisor_log_review"),
        ]


class Milestone(models.Model):
    advisor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="milestones")
    title = models.CharField(max_length=150)
    description = models.CharField(max_length=500, blank=True)
    week_number = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(60)])
    due_date = models.DateField()
    max_score = models.PositiveSmallIntegerField(default=100, validators=[MinValueValidator(1), MaxValueValidator(1000)])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["week_number", "due_date"]
        constraints = [models.UniqueConstraint(fields=["advisor", "title"], name="uniq_milestone_title_per_advisor")]
        indexes = [models.Index(fields=["advisor", "week_number"], name="milestone_adv_week_idx")]

    def __str__(self):
        return f"Week {self.week_number}: {self.title}"


def submission_upload_path(instance, filename):
    # Random server-side name: the client-supplied filename is never used on disk.
    return f"submissions/{instance.placement_id}/{uuid.uuid4().hex}.pdf"


class Submission(models.Model):
    placement = models.ForeignKey(Placement, on_delete=models.CASCADE, related_name="submissions")
    milestone = models.ForeignKey(Milestone, on_delete=models.CASCADE, related_name="submissions")
    file = models.FileField(upload_to=submission_upload_path)
    original_name = models.CharField(max_length=200)
    file_size = models.PositiveIntegerField()
    uploaded_at = models.DateTimeField(auto_now=True)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    feedback = models.CharField(max_length=1000, blank=True)
    graded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="graded_submissions"
    )
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        constraints = [models.UniqueConstraint(fields=["placement", "milestone"], name="uniq_submission_per_milestone")]
        indexes = [models.Index(fields=["score", "uploaded_at"], name="sub_score_uploaded_idx")]

    @property
    def is_graded(self):
        return self.score is not None


class AuditLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries")
    username = models.CharField(max_length=150, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    action = models.CharField(max_length=80)
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=255)
    status_code = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["created_at"], name="audit_created_idx"),
            models.Index(fields=["action", "created_at"], name="audit_action_created_idx"),
            models.Index(fields=["user", "created_at"], name="audit_user_created_idx"),
        ]
