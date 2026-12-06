"""
Business logic. All hour calculations are done by database aggregation in the ORM
(Sum over clock_out - clock_in), never by looping rows in Python.
"""
from collections import defaultdict
import calendar as _calendar
from datetime import date, timedelta

from django.db.models import Count, DurationField, ExpressionWrapper, F, Max, Q, Sum
from django.utils import timezone

from .models import AttendanceCorrection, DailyLog, Milestone, Placement, Submission
from .risk import risk_for

# Duration of one log row, computed inside the database.
LOG_DURATION = ExpressionWrapper(F("clock_out") - F("clock_in"), output_field=DurationField())
# Same thing, but reached across the Placement -> logs join (for per-student annotations).
JOINED_DURATION = ExpressionWrapper(F("logs__clock_out") - F("logs__clock_in"), output_field=DurationField())


def to_hours(td):
    return round(td.total_seconds() / 3600, 2) if td else 0.0


def get_placement(user):
    return Placement.objects.select_related("company", "advisor", "student").filter(student=user, is_approved=True).first()


def placement_milestones(placement):
    return Milestone.objects.filter(
        advisor_id=placement.advisor_id,
        due_date__range=(placement.start_date, placement.end_date),
    )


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


# --------------------------------------------------------------------------- attendance calendar
def parse_month(value, today=None):
    """'YYYY-MM' -> first day of that month, or None when malformed. Empty -> current month."""
    today = today or timezone.localdate()
    if not value:
        return today.replace(day=1)
    try:
        year, month = (int(part) for part in value.split("-", 1))
        return date(year, month, 1)
    except (ValueError, TypeError):
        return None


def calendar_for(placement, first_day):
    """All logs for one calendar month plus the placement bounds the UI needs to grey out dates."""
    last_day = first_day.replace(day=_calendar.monthrange(first_day.year, first_day.month)[1])
    logs = list(placement.logs.filter(log_date__gte=first_day, log_date__lte=last_day).order_by("log_date"))
    # An older log that is still open ("currently clocked in") may belong to an earlier month.
    open_log = placement.logs.filter(clock_out__isnull=True).order_by("-log_date").first()
    days = []
    for log in logs:
        item = serialize_log(log)
        item["state"] = "open" if log.clock_out is None else log.status
        days.append(item)
    return {
        "month": first_day.strftime("%Y-%m"),
        "days": days,
        "open_date": open_log.log_date.isoformat() if open_log else None,
        "start": placement.start_date.isoformat(),
        "end": placement.end_date.isoformat(),
        "today": timezone.localdate().isoformat(),
    }


# --------------------------------------------------------------------------- advisor overview
def missing_overdue_reports(advisor):
    """Yield each approved placement and its overdue milestones without submissions."""
    today = timezone.localdate()
    placements = list(Placement.objects.filter(advisor=advisor, is_approved=True).select_related("student"))
    milestones = list(Milestone.objects.filter(advisor=advisor, due_date__lt=today).order_by("due_date", "pk"))
    submitted = set(Submission.objects.filter(
        placement__in=placements, milestone__in=milestones,
    ).values_list("placement_id", "milestone_id"))
    for placement in placements:
        missing = [
            milestone for milestone in milestones
            if placement.start_date <= milestone.due_date <= placement.end_date
            and (placement.pk, milestone.pk) not in submitted
        ]
        if missing:
            yield placement, missing


def overdue_by_placement(advisor):
    return {placement.pk: len(missing) for placement, missing in missing_overdue_reports(advisor)}


def enrich_rows(advisor, rows):
    """Add overdue count, schedule gap, idle days and human-readable reasons to advisor_student_rows()."""
    overdue = overdue_by_placement(advisor)
    today = timezone.localdate()
    for r in rows:
        start, end = date.fromisoformat(r["start"]), date.fromisoformat(r["end"])
        total_days = max((end - start).days, 1)
        elapsed = min(max((today - start).days, 0), total_days) / total_days
        expected = round(elapsed * 100, 1)
        r["expected_percent"] = expected
        r["behind_by"] = max(round(expected - r["percent"], 1), 0)
        last = date.fromisoformat(r["last_log"]) if r["last_log"] else None
        r["idle_days"] = (today - (last or start)).days if today >= start else 0
        r["overdue_reports"] = overdue.get(r["id"], 0)

        reasons = []
        if r["risk"] != "completed":
            if today > end:
                reasons.append("Placement period ended with hours still short")
            if r["behind_by"] > 10:
                reasons.append(f"{r['behind_by']:.0f}% behind schedule")
            if today >= start and r["idle_days"] >= 4:
                reasons.append("No attendance logged yet" if not last else f"No attendance for {r['idle_days']} days")
        if r["pending_logs"]:
            reasons.append(f"{r['pending_logs']} log{'s' if r['pending_logs'] != 1 else ''} awaiting review")
        if r["overdue_reports"]:
            reasons.append(f"{r['overdue_reports']} overdue report{'s' if r['overdue_reports'] != 1 else ''}")
        if r["ungraded_submissions"]:
            reasons.append(f"{r['ungraded_submissions']} report{'s' if r['ungraded_submissions'] != 1 else ''} to grade")
        r["reasons"] = reasons
        r["attention_score"] = (
            {"high": 60, "medium": 25}.get(r["risk"], 0)
            + min(r["pending_logs"], 10) * 3
            + min(r["overdue_reports"], 10) * 8
            + min(r["ungraded_submissions"], 10) * 2
            + min(r["idle_days"], 14)
        )
    return rows


def advisor_activity(advisor, limit=12):
    """Newest-first feed of student submissions and advisor decisions."""
    local = timezone.localtime
    events = []
    base = {"placement__advisor": advisor, "placement__is_approved": True}

    logs = (DailyLog.objects.filter(clock_out__isnull=False, **base)
            .select_related("placement__student").order_by("-updated_at")[:limit])
    for log in logs:
        name, day = log.placement.student.display_name, f"{log.log_date:%b %d}"
        if log.status == DailyLog.Status.PENDING:
            kind, at, text = "log_submitted", log.updated_at, f"{name} submitted attendance for {day} ({log.hours:.1f} h)"
        elif log.status == DailyLog.Status.APPROVED:
            kind, at, text = "log_approved", log.reviewed_at or log.updated_at, f"Approved {name}’s log for {day}"
        else:
            kind, at, text = "log_rejected", log.reviewed_at or log.updated_at, f"Returned {name}’s log for {day}"
        events.append({"type": kind, "text": text, "at": local(at).isoformat(), "placement_id": log.placement_id})

    subs = (Submission.objects.filter(placement__advisor=advisor, placement__is_approved=True)
            .select_related("placement__student", "milestone").order_by("-uploaded_at")[:limit])
    for sub in subs:
        name = sub.placement.student.display_name
        if sub.is_graded:
            at = sub.graded_at or sub.uploaded_at
            events.append({"type": "report_graded", "at": local(at).isoformat(), "placement_id": sub.placement_id,
                           "text": f"Graded {name}’s {sub.milestone.title} ({sub.score}/{sub.milestone.max_score})"})
        else:
            events.append({"type": "report_submitted", "at": local(sub.uploaded_at).isoformat(), "placement_id": sub.placement_id,
                           "text": f"{name} uploaded {sub.milestone.title}"})

    corrections = (AttendanceCorrection.objects.filter(log__placement__advisor=advisor, log__placement__is_approved=True)
                   .select_related("log__placement__student").order_by("-created_at")[:limit])
    for c in corrections:
        name = c.log.placement.student.display_name
        if c.status == AttendanceCorrection.Status.PENDING:
            events.append({"type": "correction_requested", "at": local(c.created_at).isoformat(), "placement_id": c.log.placement_id,
                           "text": f"{name} requested a time correction for {c.log.log_date:%b %d}"})

    events.sort(key=lambda e: e["at"], reverse=True)
    return events[:limit]
