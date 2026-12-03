from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..forms import ClockOutForm, SubmissionForm
from ..http import fail, form_fail, json_body, ok
from ..models import DailyLog, Milestone, Submission
from ..services import (daily_hours_series, get_placement, serialize_log, serialize_submission, student_progress)
from django.conf import settings


def dashboard(request):
    return render(request, "student/dashboard.html", {"placement": get_placement(request.user)})


def _placement_or_409(request):
    placement = get_placement(request.user)
    if not placement:
        return None, fail("Your account has no OJT placement yet. Contact your advisor.", 409)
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
    log.clock_out = now
    log.tasks = form.cleaned_data["tasks"]
    log.status = DailyLog.Status.PENDING
    log.save(update_fields=["clock_out", "tasks", "status", "updated_at"])
    return ok(log=serialize_log(log))


@require_GET
def api_logs(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    qs = placement.logs.all()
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
    if request.method == "DELETE":
        log.delete()
        return ok(deleted=pk)
    body = json_body(request)
    if body is None:
        return fail("Invalid JSON body.")
    if log.clock_out is None:
        return fail("Clock out first, then edit your tasks.", 409)
    form = ClockOutForm(body)
    if not form.is_valid():
        return form_fail(form)
    log.tasks = form.cleaned_data["tasks"]
    log.status = DailyLog.Status.PENDING          # an edited/rejected log goes back into the review queue
    log.reviewed_by, log.reviewed_at, log.remarks = None, None, ""
    log.save()
    return ok(log=serialize_log(log))


@require_GET
def api_milestones(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
    subs = {s.milestone_id: s for s in placement.submissions.all()}
    items = []
    for m in Milestone.objects.filter(advisor=placement.advisor):
        sub = subs.get(m.pk)
        items.append({
            "id": m.pk, "title": m.title, "description": m.description, "week": m.week_number,
            "due_date": m.due_date.isoformat(), "max_score": m.max_score,
            "overdue": sub is None and m.due_date < timezone.localdate(),
            "submission": serialize_submission(sub, m) if sub else None,
        })
    return ok(milestones=items, max_upload_mb=settings.MAX_UPLOAD_SIZE_MB)


@require_POST
def api_submit(request):
    placement, err = _placement_or_409(request)
    if err:
        return err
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
