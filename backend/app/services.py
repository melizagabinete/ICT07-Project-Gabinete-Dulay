"""
Business logic. All hour calculations are done by database aggregation in the ORM
(Sum over clock_out - clock_in), never by looping rows in Python.
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, DurationField, ExpressionWrapper, F, Max, Q, Sum
from django.utils import timezone

from .models import DailyLog, Placement, Submission
from .risk import risk_for

# Duration of one log row, computed inside the database.
LOG_DURATION = ExpressionWrapper(F("clock_out") - F("clock_in"), output_field=DurationField())
# Same thing, but reached across the Placement -> logs join (for per-student annotations).
JOINED_DURATION = ExpressionWrapper(F("logs__clock_out") - F("logs__clock_in"), output_field=DurationField())


def to_hours(td):
    return round(td.total_seconds() / 3600, 2) if td else 0.0


def get_placement(user):
    return Placement.objects.select_related("company", "advisor", "student").filter(student=user, is_approved=True).first()


def student_progress(placement):
    """Aggregate approved / pending hours for one placement with a single query."""
    agg = placement.logs.filter(clock_out__isnull=False).aggregate(
        approved=Sum(LOG_DURATION, filter=Q(status=DailyLog.Status.APPROVED)),
        pending=Sum(LOG_DURATION, filter=Q(status=DailyLog.Status.PENDING)),
        last_log=Max("log_date"),
    )
    approved, pending = to_hours(agg["approved"]), to_hours(agg["pending"])
    required = placement.required_hours
    today = timezone.localdate()
    return {
        "required": required,
        "approved": approved,
        "pending": pending,
        "remaining": round(max(required - approved, 0), 2),
        "percent": min(100.0, round(approved / required * 100, 1)),
        "projected": min(100.0, round((approved + pending) / required * 100, 1)),
        "days_left": max((placement.end_date - today).days, 0),
        "risk": risk_for(required, approved, placement.start_date, placement.end_date, agg["last_log"], today),
    }


def serialize_log(log):
    local = timezone.localtime
    return {
        "id": log.pk,
        "date": log.log_date.isoformat(),
        "clock_in": local(log.clock_in).isoformat(),
        "clock_out": local(log.clock_out).isoformat() if log.clock_out else None,
        "hours": log.hours,
        "tasks": log.tasks,
        "status": log.status,
        "remarks": log.remarks,
        "reviewed_at": local(log.reviewed_at).isoformat() if log.reviewed_at else None,
        "version": log.updated_at.isoformat(),
        "correction_url": f"/student/corrections/{log.pk}/",

        "editable": log.status != DailyLog.Status.APPROVED and log.clock_out is not None,
        "deletable": log.status != DailyLog.Status.APPROVED and not (
            getattr(log, "has_correction", False) or getattr(log, "has_supervisor_review", False)
        ),
    }


def serialize_submission(sub, milestone=None):
    milestone = milestone or sub.milestone
    return {
        "id": sub.pk,
        "name": sub.original_name,
        "size_kb": round(sub.file_size / 1024, 1),
        "uploaded_at": timezone.localtime(sub.uploaded_at).isoformat(),
        "late": timezone.localtime(sub.uploaded_at).date() > milestone.due_date,
        "score": sub.score,
        "max_score": milestone.max_score,
        "feedback": sub.feedback,
        "graded": sub.is_graded,
        "download_url": f"/files/submissions/{sub.pk}/",
    }


def daily_hours_series(placement, days=14):
    """Stacked series for the student's Chart.js bar chart (approved vs pending hours per day)."""
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    rows = (
        placement.logs.filter(log_date__gte=start, clock_out__isnull=False)
        .values("log_date", "status")
        .annotate(total=Sum(LOG_DURATION))
    )
    buckets = defaultdict(lambda: defaultdict(float))
    for r in rows:
        buckets[r["log_date"]][r["status"]] += to_hours(r["total"])
    dates = [start + timedelta(days=i) for i in range(days)]
    return {
        "labels": [d.strftime("%b %d") for d in dates],
        "approved": [round(buckets[d][DailyLog.Status.APPROVED], 2) for d in dates],
        "pending": [round(buckets[d][DailyLog.Status.PENDING], 2) for d in dates],
        "rejected": [round(buckets[d][DailyLog.Status.REJECTED], 2) for d in dates],
    }


def advisor_student_rows(advisor, risk=None, query=None):
    """
    One row per advisee with hours aggregated in the ORM. Filtering by risk happens after
    the aggregation because risk is derived from the aggregated hours + dates.
    """
    qs = Placement.objects.filter(advisor=advisor, is_approved=True).select_related("student", "company")
    if query:
        qs = qs.filter(
            Q(student__first_name__icontains=query) | Q(student__last_name__icontains=query)
            | Q(student__username__icontains=query) | Q(company__name__icontains=query)
        )
    qs = qs.annotate(
        approved_td=Sum(JOINED_DURATION, filter=Q(logs__status=DailyLog.Status.APPROVED, logs__clock_out__isnull=False)),
        pending_logs=Count("logs", filter=Q(logs__status=DailyLog.Status.PENDING, logs__clock_out__isnull=False)),
        last_log=Max("logs__log_date"),
    ).order_by("student__last_name", "student__first_name")

    placements = list(qs)
    ungraded = dict(
        Submission.objects.filter(placement__in=placements, score__isnull=True)
        .values_list("placement").annotate(c=Count("id"))
    )
    today = timezone.localdate()
    rows = []
    for p in placements:
        approved = to_hours(p.approved_td)
        level = risk_for(p.required_hours, approved, p.start_date, p.end_date, p.last_log, today)
        if risk and level != risk:
            continue
        rows.append({
            "id": p.pk,
            "name": p.student.display_name,
            "username": p.student.username,
            "company": p.company.name,
            "required": p.required_hours,
            "approved": approved,
            "percent": min(100.0, round(approved / p.required_hours * 100, 1)),
            "pending_logs": p.pending_logs,
            "ungraded_submissions": ungraded.get(p.pk, 0),
            "last_log": p.last_log.isoformat() if p.last_log else None,
            "start": p.start_date.isoformat(),
            "end": p.end_date.isoformat(),
            "risk": level,
        })
    return rows
