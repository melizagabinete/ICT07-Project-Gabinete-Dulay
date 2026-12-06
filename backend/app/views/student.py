from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..forms import ClockOutForm, SubmissionForm
from ..http import fail, form_fail, json_body, ok
from ..models import AttendanceCorrection, DailyLog, Submission, SupervisorReview
from ..services import (calendar_for, daily_hours_series, get_placement, parse_month, placement_milestones,
                        serialize_log, serialize_submission, student_progress)
from django.conf import settings


def dashboard(request):
    placement = get_placement(request.user)
    return render(request, "student/dashboard.html", {
        "placement": placement,
        "placement_pending": not placement and hasattr(request.user, "placement"),
    })


def _placement_or_409(request):
    placement = get_placement(request.user)
    if not placement:
        return None, fail("An approved placement is required. Contact your school coordinator.", 409)
    return placement, None


@require_GET
def api_summary(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    open_log = placement.logs.filter(clock_out__isnull=True).order_by("-log_date").first()
    today_log = placement.logs.filter(log_date=timezone.localdate()).first()
    return ok(
        summary=student_progress(placement),
        today=serialize_log(today_log) if today_log else None,
        open_log=serialize_log(open_log) if open_log else None,
        today_date=timezone.localdate().isoformat(),
    )


@require_POST
def api_clock_in(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    today = timezone.localdate()
    if not (placement.start_date <= today <= placement.end_date):
        return fail("Today is outside your OJT period.", 409)
    stale = placement.logs.filter(clock_out__isnull=True).exclude(log_date=today).first()
    if stale:
        return fail(f"You still have an open log from {stale.log_date:%b %d}. Clock out of it first.", 409)
    try:
        with transaction.atomic():
            log, created = DailyLog.objects.get_or_create(
                placement=placement, log_date=today, defaults={"clock_in": timezone.now()}
            )
    except IntegrityError:
        created = False
    if not created:
        return fail("You have already clocked in today.", 409)
    return ok(log=serialize_log(log))


@require_POST
def api_clock_out(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    body = json_body(request)
    if body is None:
        return fail("Invalid JSON body.")
    form = ClockOutForm(body)
    if not form.is_valid():
        return form_fail(form)
    log = placement.logs.filter(clock_out__isnull=True).order_by("-log_date").first()
    if not log:
        return fail("You are not clocked in.", 409)
    now = timezone.now()
    if now <= log.clock_in:
        return fail("Clock-out must be after clock-in.", 409)
    if now - log.clock_in > timedelta(hours=24):
        return fail("This clock-in is more than 24 hours old. Request a time correction for the actual hours worked.", 409)
    updated = placement.logs.filter(pk=log.pk, clock_out__isnull=True, updated_at=log.updated_at).update(
        clock_out=now, tasks=form.cleaned_data["tasks"], status=DailyLog.Status.PENDING, updated_at=now,
    )
    if not updated:
        return fail("This log changed. Refresh your attendance before trying again.", 409)
    log.refresh_from_db()
    return ok(log=serialize_log(log))


@require_GET
def api_logs(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    qs = placement.logs.annotate(
        has_correction=Exists(AttendanceCorrection.objects.filter(log_id=OuterRef("pk"))),
        has_supervisor_review=Exists(SupervisorReview.objects.filter(log_id=OuterRef("pk"))),
    )
    status = request.GET.get("status", "")
    if status in DailyLog.Status.values:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()[:100]
    if q:
        qs = qs.filter(Q(tasks__icontains=q) | Q(remarks__icontains=q))
    try:
        limit = min(max(int(request.GET.get("limit", 100)), 1), 200)
    except ValueError:
        limit = 100
    return ok(logs=[serialize_log(l) for l in qs[:limit]])


@require_http_methods(["PATCH", "DELETE"])
def api_log_detail(request, pk):
    placement, err = _placement_or_409(request)
    if err:
        return err
    log = get_object_or_404(DailyLog, pk=pk, placement=placement)      # scoped: no access to other students' rows
    if log.status == DailyLog.Status.APPROVED:
        return fail("Approved logs are locked and cannot be changed.", 409)
    current_log = placement.logs.filter(pk=pk, status=log.status, updated_at=log.updated_at)
    if request.method == "DELETE":
        try:
            deleted, _ = current_log.delete()
        except ProtectedError:
            return fail("Logs with a correction request or supervisor review are kept for attendance history.", 409)
        if not deleted:
            return fail("This log changed. Refresh your daily logs and try again.", 409)
        return ok(deleted=pk)
    body = json_body(request)
    if body is None:
        return fail("Invalid JSON body.")
    if log.clock_out is None:
        return fail("Clock out first, then edit your tasks.", 409)
    form = ClockOutForm(body)
    if not form.is_valid():
        return form_fail(form)
    tasks = form.cleaned_data["tasks"]
    if log.status == DailyLog.Status.REJECTED and tasks == log.tasks.strip():
        return fail("Revise your task description before resubmitting this log.", 400)
    updated = current_log.update(
        tasks=tasks, status=DailyLog.Status.PENDING,
        reviewed_by=None, reviewed_at=None, remarks="", updated_at=timezone.now(),
    )
    if not updated:
        return fail("This log changed. Refresh your daily logs and try again.", 409)
    log.refresh_from_db()
    return ok(log=serialize_log(log))


@require_GET
def api_milestones(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    subs = {sub.milestone_id: sub for sub in placement.submissions.select_related("milestone")}
    assigned = {milestone.pk: milestone for milestone in placement_milestones(placement)}
    milestones = {**{pk: sub.milestone for pk, sub in subs.items()}, **assigned}
    items = []
    today = timezone.localdate()
    reminder_end = today + timedelta(days=3)
    for m in sorted(milestones.values(), key=lambda m: (m.week_number, m.due_date, m.pk)):
        sub = subs.get(m.pk)
        is_assigned = m.pk in assigned
        missing = is_assigned and sub is None
        items.append({
            "id": m.pk, "title": m.title, "description": m.description, "week": m.week_number,
            "due_date": m.due_date.isoformat(), "max_score": m.max_score,
            "overdue": missing and m.due_date < today,
            "reminder": missing and m.due_date <= reminder_end,
            "can_upload": is_assigned and (sub is None or not sub.is_graded),
            "submission": serialize_submission(sub, m) if sub else None,
        })
    return ok(milestones=items, max_upload_mb=settings.MAX_UPLOAD_SIZE_MB)


@require_POST
def api_submit(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    if settings.ON_VERCEL and not settings.S3_BUCKET_NAME:
        return fail("Report upload is temporarily unavailable until private storage is connected.", 503)
    form = SubmissionForm(request.POST, request.FILES, placement=placement)
    if not form.is_valid():
        return form_fail(form)
    existing = placement.submissions.filter(milestone=form.milestone).first()
    if existing and existing.is_graded:
        return fail("This report has already been graded and can no longer be replaced.", 409)
    upload = form.cleaned_data["file"]
    name = upload.name.replace("\\", "/").split("/")[-1][:200]
    if existing:
        old_file = existing.file
        old_name = old_file.name
        existing.file, existing.original_name, existing.file_size = upload, name, upload.size
        existing.save()
        old_file.storage.delete(old_name)               # remove the superseded PDF from disk
        sub = existing
    else:
        sub = Submission.objects.create(placement=placement, milestone=form.milestone, file=upload,
                                        original_name=name, file_size=upload.size)
    return ok(submission=serialize_submission(sub, form.milestone))


@require_GET
def api_chart(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    return ok(chart=daily_hours_series(placement))


@require_GET
def api_calendar(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    first_day = parse_month(request.GET.get("month", "").strip())
    if first_day is None:
        return fail("Month must be formatted as YYYY-MM.")
    return ok(calendar=calendar_for(placement, first_day))
