from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .. import reports as engine
from ..models import Submission
from ..services import advisor_student_rows, get_placement, student_progress


def _attachment(content, filename, content_type):
    resp = HttpResponse(content, content_type=content_type)
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


def advisor_students_csv(request):
    rows = advisor_student_rows(request.user, risk=request.GET.get("risk") or None, query=request.GET.get("q", "").strip()[:100])
    header = ["Student", "Username", "Company", "Approved hours", "Required hours", "Progress %",
              "Pending logs", "Ungraded reports", "Last log", "Risk"]
    data = [[r["name"], r["username"], r["company"], r["approved"], r["required"], r["percent"],
             r["pending_logs"], r["ungraded_submissions"], r["last_log"] or "", r["risk"]] for r in rows]
    return _attachment(engine.build_csv(header, data), f"ojt-students-{timezone.localdate()}.csv", "text/csv")


def advisor_students_pdf(request):
    rows = advisor_student_rows(request.user, risk=request.GET.get("risk") or None, query=request.GET.get("q", "").strip()[:100])
    return _attachment(engine.advisor_students_pdf(request.user.display_name, rows),
                       f"ojt-students-{timezone.localdate()}.pdf", "application/pdf")


def _student_logs(placement):
    local = timezone.localtime
    return [{
        "date": l.log_date.isoformat(),
        "in": local(l.clock_in).strftime("%H:%M"),
        "out": local(l.clock_out).strftime("%H:%M") if l.clock_out else "-",
        "hours": l.hours, "status": l.get_status_display(), "tasks": l.tasks,
    } for l in placement.logs.order_by("log_date")]


def student_logs_csv(request):
    placement = get_placement(request.user)
    logs = _student_logs(placement) if placement else []
    data = [[l["date"], l["in"], l["out"], l["hours"], l["status"], l["tasks"]] for l in logs]
    return _attachment(engine.build_csv(["Date", "Clock in", "Clock out", "Hours", "Status", "Tasks"], data),
                       "my-ojt-logs.csv", "text/csv")


def student_report_pdf(request):
    placement = get_placement(request.user)
    if not placement:
        return HttpResponse("No placement found.", status=409)
    pdf = engine.student_dtr_pdf(request.user.display_name, placement.company.name, placement.advisor.display_name,
                                 student_progress(placement), _student_logs(placement))
    return _attachment(pdf, "my-ojt-time-record.pdf", "application/pdf")


def submission_file(request, pk):
    """Permission-checked download: only the owning student or their assigned advisor."""
    sub = get_object_or_404(Submission.objects.select_related("placement"), pk=pk)
    if request.user.pk not in (sub.placement.student_id, sub.placement.advisor_id):
        return HttpResponse("Forbidden", status=403)
    try:
        file = sub.file.open("rb")
    except FileNotFoundError as exc:
        raise Http404("The report file is unavailable.") from exc
    resp = FileResponse(file, as_attachment=True, filename=sub.original_name, content_type="application/pdf")
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
