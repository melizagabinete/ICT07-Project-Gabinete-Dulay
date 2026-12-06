from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..forms import GradeForm, MilestoneForm, ReviewForm
from ..http import fail, form_fail, json_body, ok
from ..models import AttendanceCorrection, DailyLog, Milestone, Placement, Submission
from ..services import (advisor_activity, advisor_student_rows, enrich_rows, overdue_by_placement, serialize_log,
                        serialize_submission, student_progress)


def dashboard(request):
    return render(request, "advisor/dashboard.html")


@require_GET
def api_summary(request):
    rows = advisor_student_rows(request.user)
    counts = {"high": 0, "medium": 0, "low": 0, "completed": 0}
    for r in rows:
        counts[r["risk"]] += 1
    overdue_total = sum(overdue_by_placement(request.user).values())
    return ok(
        total_students=len(rows),
        risk=counts,
        pending_logs=sum(r["pending_logs"] for r in rows),
        pending_corrections=AttendanceCorrection.objects.filter(
            log__placement__advisor=request.user, log__placement__is_approved=True,
            status=AttendanceCorrection.Status.PENDING,
        ).count(),
        alerts=counts["high"] + overdue_total,
        overdue_reports=overdue_total,
        ungraded=sum(r["ungraded_submissions"] for r in rows),
        avg_progress=round(sum(r["percent"] for r in rows) / len(rows), 1) if rows else 0,
    )


@require_GET
def api_students(request):
    risk = request.GET.get("risk", "")
    risk = risk if risk in ("high", "medium", "low", "completed") else None
    students = enrich_rows(request.user, advisor_student_rows(request.user, risk=risk, query=request.GET.get("q", "").strip()[:100]))
    if request.GET.get("pending") == "1":
        students = [student for student in students if student["pending_logs"]]
    return ok(students=students)


def _own_placement(request, pk):
    return get_object_or_404(Placement.objects.select_related("student", "company"), pk=pk, advisor=request.user, is_approved=True)


@require_GET
def api_student_logs(request, pk):
    placement = _own_placement(request, pk)
    snapshot = timezone.now()
    logs = placement.logs.all()
    pending = logs.filter(status=DailyLog.Status.PENDING, clock_out__isnull=False)
    visible_logs = pending if request.GET.get("pending") == "1" else logs
    return ok(
        student={"id": placement.pk, "name": placement.student.display_name, "company": placement.company.name},
        summary=student_progress(placement),
        logs=[_serialize_advisor_log(log) for log in visible_logs.prefetch_related("supervisor_reviews__supervisor")[:200]],
        pending_ids=list(pending.filter(updated_at__lte=snapshot).values_list("pk", flat=True)),
        review_snapshot=snapshot.isoformat(),
    )


def _serialize_advisor_log(log):
    data = serialize_log(log)
    data["supervisor_reviews"] = [{
        "supervisor": review.supervisor.display_name if review.supervisor else "Former supervisor",
        "recommendation": review.get_recommendation_display(),
        "note": review.note,
        "current": review.log_version == log.updated_at,
    } for review in log.supervisor_reviews.all()]
    return data


@require_POST
def api_review_log(request, pk):
    log = get_object_or_404(DailyLog, pk=pk, placement__advisor=request.user, placement__is_approved=True)   # only your own advisees' logs
    body = json_body(request)
    if body is None:
        return fail("Invalid JSON body.")
    form = ReviewForm(body)
    if not form.is_valid():
        return form_fail(form)
    if log.clock_out is None:
        return fail("This log is still open (student has not clocked out).", 409)
    if log.status != DailyLog.Status.PENDING:
        return fail("This log already has a decision. Review is available when a log is pending.", 409)
    if "version" in body and body["version"] != log.updated_at.isoformat():
        return fail("This log changed since you opened it. Refresh the logs before reviewing it.", 409)

    status = DailyLog.Status.APPROVED if form.cleaned_data["action"] == "approve" else DailyLog.Status.REJECTED
    reviewed_at = timezone.now()
    updated = DailyLog.objects.filter(
        pk=log.pk, status=DailyLog.Status.PENDING, updated_at=log.updated_at, clock_out__isnull=False,
    ).update(
        status=status, remarks=form.cleaned_data["remarks"],
        reviewed_by=request.user, reviewed_at=reviewed_at, updated_at=reviewed_at,
    )
    if not updated:
        return fail("This log changed during review. Refresh the logs to see its current status.", 409)
    log.refresh_from_db()
    return ok(
        log=_serialize_advisor_log(log), summary=student_progress(log.placement),
    )


@require_POST
def api_approve_all(request, pk):
    placement = _own_placement(request, pk)
    pending = placement.logs.filter(status=DailyLog.Status.PENDING, clock_out__isnull=False)
    if request.body:
        body = json_body(request)
        if not isinstance(body, dict):
            return fail("Invalid JSON body.")
        if "log_ids" in body:
            log_ids = body["log_ids"]
            if not isinstance(log_ids, list) or any(type(pk) is not int or pk < 1 or pk > 2**63 - 1 for pk in log_ids):
                return fail("Invalid log IDs.")
            pending = pending.filter(pk__in=log_ids)
        if "review_snapshot" in body:
            snapshot = body["review_snapshot"]
            try:
                timestamp = parse_datetime(snapshot) if isinstance(snapshot, str) else None
            except ValueError:
                timestamp = None
            if timestamp is None or timezone.is_naive(timestamp):
                return fail("Invalid review snapshot.")
            pending = pending.filter(updated_at__lte=timestamp)
    reviewed_at = timezone.now()
    count = pending.update(
        status=DailyLog.Status.APPROVED, reviewed_by=request.user, reviewed_at=reviewed_at,
        updated_at=reviewed_at, remarks="",
    )
    return ok(approved=count, summary=student_progress(placement))


@require_GET
def api_submissions(request):
    qs = Submission.objects.filter(placement__advisor=request.user).select_related("placement__student", "milestone")
    status = request.GET.get("status", "pending")
    if status == "pending":
        qs = qs.filter(score__isnull=True)
    elif status == "graded":
        qs = qs.filter(score__isnull=False)
    q = request.GET.get("q", "").strip()[:100]
    if q:
        qs = qs.filter(Q(placement__student__first_name__icontains=q) | Q(placement__student__last_name__icontains=q)
                       | Q(milestone__title__icontains=q))
    items = []
    for s in qs[:200]:
        item = serialize_submission(s)
        item.update(student=s.placement.student.display_name, milestone=s.milestone.title, week=s.milestone.week_number)
        items.append(item)
    return ok(submissions=items)


@require_POST
def api_grade(request, pk):
    sub = get_object_or_404(Submission.objects.select_related("milestone"), pk=pk, placement__advisor=request.user)
    body = json_body(request)
    if body is None:
        return fail("Invalid JSON body.")
    form = GradeForm(body, max_score=sub.milestone.max_score)
    if not form.is_valid():
        return form_fail(form)
    sub.score = form.cleaned_data["score"]
    sub.feedback = form.cleaned_data["feedback"]
    sub.graded_by, sub.graded_at = request.user, timezone.now()
    sub.save()
    return ok(submission=serialize_submission(sub))


@require_http_methods(["GET", "POST"])
def api_milestones(request):
    if request.method == "GET":
        items = [{"id": m.pk, "title": m.title, "description": m.description, "week": m.week_number,
                  "due_date": m.due_date.isoformat(), "max_score": m.max_score,
                  "submissions": m.submissions.count()}
                 for m in Milestone.objects.filter(advisor=request.user)]
        return ok(milestones=items)
    body = json_body(request)
    if body is None:
        return fail("Invalid JSON body.")
    form = MilestoneForm(body, advisor=request.user)
    if not form.is_valid():
        return form_fail(form)
    m = form.save(commit=False)
    m.advisor = request.user
    m.save()
    return ok(milestone={"id": m.pk, "title": m.title})


@require_http_methods(["DELETE"])
def api_milestone_delete(request, pk):
    m = get_object_or_404(Milestone, pk=pk, advisor=request.user)
    if m.submissions.exists():
        return fail("This milestone already has submissions and cannot be deleted.", 409)
    m.delete()
    return ok(deleted=pk)


@require_GET
def api_chart(request):
    rows = advisor_student_rows(request.user)
    counts = {"high": 0, "medium": 0, "low": 0, "completed": 0}
    for r in rows:
        counts[r["risk"]] += 1
    return ok(
        risk=counts,
        progress={"labels": [r["name"] for r in rows], "percent": [r["percent"] for r in rows]},
    )


@require_GET
def api_overview(request):
    """Everything the advisor 'at a glance' panels need, built from one set of aggregated rows."""
    rows = enrich_rows(request.user, advisor_student_rows(request.user))
    attention = sorted((r for r in rows if r["reasons"] and r["risk"] != "completed"),
                       key=lambda r: r["attention_score"], reverse=True)[:8]
    ranking = [
        {"rank": i, "id": r["id"], "name": r["name"], "approved": r["approved"], "required": r["required"],
         "percent": r["percent"], "risk": r["risk"]}
        for i, r in enumerate(sorted(rows, key=lambda r: (-r["approved"], r["name"])), start=1)
    ]
    watch = sorted((r for r in rows if r["risk"] in ("high", "medium")),
                   key=lambda r: ({"high": 0, "medium": 1}[r["risk"]], -r["behind_by"], -r["idle_days"]))
    return ok(attention=attention, ranking=ranking, risk_watch=watch, activity=advisor_activity(request.user))
