import hashlib
import secrets
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from ..forms import ReviewForm
from ..models import AttendanceCorrection, DailyLog, Milestone, Placement, Submission, SupervisorInvitation, SupervisorReview, User
from ..services import advisor_student_rows, get_placement
from ..workflow_forms import CorrectionForm, InvitationForm, PlacementApprovalForm, SupervisorReviewForm, SupervisorSignupForm


def corrections_for(**filters):
    return AttendanceCorrection.objects.filter(**filters).select_related("log__placement__student", "decided_by")


def student_corrections(request):
    rows = corrections_for(log__placement__student=request.user, log__placement__is_approved=True)
    return render(request, "workflows/corrections.html", {"rows": rows, "heading": "My attendance corrections"})


@require_http_methods(["GET", "POST"])
def request_correction(request, pk):
    log = get_object_or_404(DailyLog, pk=pk, placement__student=request.user, placement__is_approved=True)
    pending = log.corrections.filter(status=AttendanceCorrection.Status.PENDING).exists()
    initial = {"proposed_in": timezone.localtime(log.clock_in), "tasks": log.tasks, "version": log.updated_at.isoformat()}
    if log.clock_out:
        initial["proposed_out"] = timezone.localtime(log.clock_out)
    form = CorrectionForm(request.POST or None, log=log, initial=initial)
    if request.method == "POST" and not pending and form.is_valid():
        try:
            with transaction.atomic():
                current = get_object_or_404(DailyLog.objects.select_for_update(), pk=log.pk)
                version = form.cleaned_data.pop("version")
                if current.updated_at.isoformat() != version:
                    form.add_error(None, "This log changed. Reopen it to enter a correction.")
                elif current.corrections.filter(status=AttendanceCorrection.Status.PENDING).exists():
                    form.add_error(None, "This log already has a pending correction.")
                else:
                    AttendanceCorrection.objects.create(
                        log=current, original_in=current.clock_in, original_out=current.clock_out,
                        original_status=current.status, original_version=current.updated_at,
                        original_tasks=current.tasks, **form.cleaned_data,
                    )
        except IntegrityError:
            form.add_error(None, "Another request was submitted for this log. Check your correction history.")
        else:
            if not form.errors:
                messages.success(request, "Correction sent to your advisor.")
                return redirect("student_corrections")
    return render(request, "workflows/request_correction.html", {
        "page_title": "Request attendance correction", "form": form, "log": log, "pending": pending,
    })


def advisor_corrections(request):
    rows = corrections_for(log__placement__advisor=request.user, log__placement__is_approved=True)
    show_history = request.GET.get("history") == "1"
    rows = rows.exclude(status=AttendanceCorrection.Status.PENDING) if show_history else rows.filter(status=AttendanceCorrection.Status.PENDING)
    return render(request, "workflows/corrections.html", {
        "rows": rows, "heading": "Attendance correction requests", "advisor_view": True, "show_history": show_history,
    })


@require_http_methods(["GET", "POST"])
def decide_correction(request, pk):
    correction = get_object_or_404(
        corrections_for(log__placement__advisor=request.user, log__placement__is_approved=True), pk=pk,
    )
    form = ReviewForm(request.POST or None)
    if request.method == "POST" and correction.status == AttendanceCorrection.Status.PENDING and form.is_valid():
        now = timezone.now()
        approved = form.cleaned_data["action"] == "approve"
        status = AttendanceCorrection.Status.APPROVED if approved else AttendanceCorrection.Status.REJECTED
        with transaction.atomic():
            claimed = AttendanceCorrection.objects.filter(
                pk=correction.pk, status=AttendanceCorrection.Status.PENDING,
            ).update(
                status=status, decided_by=request.user, decided_at=now, decision_note=form.cleaned_data["remarks"],
            )
            if claimed and approved:
                updated = DailyLog.objects.filter(
                    pk=correction.log_id, updated_at=correction.original_version,
                    placement__advisor=request.user, placement__is_approved=True,
                ).update(
                    clock_in=correction.proposed_in, clock_out=correction.proposed_out, tasks=correction.tasks,
                    status=DailyLog.Status.APPROVED, reviewed_by=request.user, reviewed_at=now,
                    remarks=form.cleaned_data["remarks"], updated_at=now,
                )
                if not updated:
                    status = AttendanceCorrection.Status.STALE
                    AttendanceCorrection.objects.filter(pk=pk).update(
                        status=status, decision_note="The log changed after the request was submitted.",
                    )
        if claimed and status == AttendanceCorrection.Status.STALE:
            messages.warning(request, "The log changed. Ask the student to submit a new correction.")
        elif claimed:
            messages.success(request, "Correction approved." if approved else "Correction rejected.")
        else:
            messages.warning(request, "This request already has a decision.")
        return redirect("advisor_corrections")
    return render(request, "workflows/decide_correction.html", {"page_title": "Review attendance correction", "correction": correction, "form": form})


def coordinator_dashboard(request):
    placements = Placement.objects.select_related("student", "advisor", "company", "supervisor")
    return render(request, "workflows/coordinator.html", {"page_title": "School coordinator", "placements": placements.order_by("is_approved", "student__last_name")})


@require_http_methods(["GET", "POST"])
@never_cache
def coordinator_placement(request, pk):
    placement = get_object_or_404(Placement.objects.select_related("student", "company", "advisor", "supervisor"), pk=pk)
    approval = PlacementApprovalForm(request.POST if request.POST.get("action") == "approve" else None, instance=placement)
    invite = InvitationForm(request.POST if request.POST.get("action") == "invite" else None)
    invite_url = ""
    action = request.POST.get("action")
    if action == "approve" and not placement.is_approved and approval.is_valid():
        updated = Placement.objects.filter(pk=pk, is_approved=False).update(
            **approval.cleaned_data, is_approved=True, approved_by=request.user, approved_at=timezone.now(),
        )
        if updated:
            messages.success(request, "Placement approved. The student can now track attendance.")
        return redirect("coordinator_placement", pk=pk)
    if action == "invite" and placement.is_approved and not placement.supervisor_id and invite.is_valid():
        email = invite.cleaned_data["email"].lower()
        existing = User.objects.filter(email__iexact=email).first()
        if existing and (existing.role != User.Role.SUPERVISOR or not existing.is_active):
            invite.add_error("email", "That address is already registered to an unavailable or different role.")
        else:
            token = secrets.token_urlsafe(32)
            with transaction.atomic():
                locked = Placement.objects.select_for_update().get(pk=pk)
                if locked.is_approved and not locked.supervisor_id:
                    SupervisorInvitation.objects.update_or_create(placement=locked, defaults={
                        "email": email, "token_digest": token_digest(token),
                        "expires_at": timezone.now() + timedelta(days=7), "used_at": None,
                    })
                    invite_url = request.build_absolute_uri(reverse("accept_supervisor_invite", args=[token]))
    if action == "remove" and placement.supervisor_id:
        with transaction.atomic():
            Placement.objects.filter(pk=pk, supervisor=placement.supervisor).update(supervisor=None)
            SupervisorInvitation.objects.filter(placement_id=pk).delete()
        messages.success(request, "Supervisor access removed.")
        return redirect("coordinator_placement", pk=pk)
    if action == "revoke" and not placement.supervisor_id:
        SupervisorInvitation.objects.filter(placement_id=pk, used_at__isnull=True).delete()
        messages.success(request, "Invitation revoked.")
        return redirect("coordinator_placement", pk=pk)
    has_invite = SupervisorInvitation.objects.filter(placement=placement, used_at__isnull=True, expires_at__gt=timezone.now()).exists()
    return render(request, "workflows/placement.html", {
        "page_title": "Manage placement", "placement": placement, "approval": approval, "invite": invite,
        "invite_url": invite_url, "has_invite": has_invite,
    })


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


@require_http_methods(["GET", "POST"])
@never_cache
def accept_supervisor_invite(request, token):
    invitation = get_object_or_404(
        SupervisorInvitation.objects.select_related("placement__company"),
        token_digest=token_digest(token), used_at__isnull=True, expires_at__gt=timezone.now(),
        placement__is_approved=True, placement__supervisor_id__isnull=True,
    )
    existing = User.objects.filter(email__iexact=invitation.email).first()
    account = request.user if request.user.is_authenticated else None
    if account and (account.role != User.Role.SUPERVISOR or account.email.lower() != invitation.email.lower()):
        return HttpResponseForbidden("Sign in with the supervisor account for this invitation.")
    form = SupervisorSignupForm(request.POST or None) if not existing and not account else None
    if request.method == "POST" and (account or (form and form.is_valid())):
        try:
            with transaction.atomic():
                # Acquire the placement first, as coordinator invitation changes do.
                placement = Placement.objects.select_for_update().get(pk=invitation.placement_id)
                if placement.supervisor_id or not placement.is_approved:
                    return render(request, "404.html", status=404)
                claimed = SupervisorInvitation.objects.filter(
                    pk=invitation.pk, token_digest=invitation.token_digest, used_at__isnull=True,
                    expires_at__gt=timezone.now(),
                ).update(used_at=timezone.now())
                if not claimed:
                    return render(request, "404.html", status=404)
                if not account:
                    data = form.cleaned_data
                    account = User.objects.create_user(
                        username=data["username"], email=invitation.email, password=data["password1"],
                        first_name=data["first_name"], last_name=data["last_name"], role=User.Role.SUPERVISOR,
                    )
                placement.supervisor = account
                placement.save(update_fields=["supervisor"])
        except IntegrityError:
            if form:
                form.add_error(None, "An account was created with these details. Sign in or ask your coordinator.")
        else:
            if not request.user.is_authenticated:
                login(request, account)
            messages.success(request, "Invitation accepted. Your assigned placement is now available.")
            return redirect("supervisor_dashboard")
    response = render(request, "workflows/accept_invite.html", {
        "invitation": invitation, "form": form, "account": account, "next_path": request.path,
    })
    # Preserve the same-origin header Chrome sends for the CSRF-protected form.
    response["Referrer-Policy"] = "same-origin"
    return response


def supervisor_dashboard(request):
    placements = Placement.objects.filter(supervisor=request.user, is_approved=True).select_related("student", "company")
    return render(request, "workflows/supervisor.html", {"page_title": "Company supervisor", "placements": placements})


def supervisor_placement(request, pk):
    placement = get_object_or_404(
        Placement.objects.select_related("student", "company"), pk=pk, supervisor=request.user, is_approved=True,
    )
    logs = placement.logs.filter(clock_out__isnull=False).prefetch_related("supervisor_reviews")
    return render(request, "workflows/supervisor.html", {"page_title": "Trainee attendance", "placement": placement, "logs": logs})


@require_http_methods(["GET", "POST"])
def supervisor_review(request, pk):
    log = get_object_or_404(
        DailyLog.objects.select_related("placement__student"), pk=pk, placement__supervisor=request.user,
        placement__is_approved=True, clock_out__isnull=False,
    )
    previous = log.supervisor_reviews.filter(supervisor=request.user, log_version=log.updated_at).first()
    form = SupervisorReviewForm(request.POST or None, initial={"version": log.updated_at.isoformat()})
    if request.method == "POST" and not previous and form.is_valid():
        with transaction.atomic():
            locked = get_object_or_404(
                Placement.objects.select_for_update(), pk=log.placement_id, supervisor=request.user, is_approved=True,
            )
            current = get_object_or_404(locked.logs.select_for_update(), pk=log.pk, clock_out__isnull=False)
            if current.updated_at.isoformat() != form.cleaned_data["version"]:
                form.add_error(None, "The log changed. Reopen it to review the current version.")
            else:
                _, created = SupervisorReview.objects.get_or_create(
                    supervisor=request.user, log=current, log_version=current.updated_at,
                    defaults={"recommendation": form.cleaned_data["recommendation"], "note": form.cleaned_data["note"]},
                )
                if created:
                    messages.success(request, "Review shared with the faculty advisor.")
                return redirect("supervisor_placement", pk=locked.pk)
    return render(request, "workflows/supervisor_review.html", {"page_title": "Review trainee work", "log": log, "form": form, "previous": previous})


def student_alerts(request):
    placement = get_placement(request.user)
    alerts = []
    today = timezone.localdate()
    if placement:
        submitted = placement.submissions.values_list("milestone_id", flat=True)
        alerts = Milestone.objects.filter(
            advisor=placement.advisor, due_date__gte=placement.start_date,
            due_date__lte=min(placement.end_date, today + timedelta(days=3)),
        ).exclude(pk__in=submitted).order_by("due_date")
    return render(request, "workflows/alerts.html", {"page_title": "Report reminders", "milestones": alerts, "today": today})


def overdue_reports(advisor):
    today = timezone.localdate()
    placements = Placement.objects.filter(advisor=advisor, is_approved=True).select_related("student")
    milestones = list(Milestone.objects.filter(advisor=advisor, due_date__lt=today).order_by("due_date"))
    submitted = set(Submission.objects.filter(
        placement__in=placements, milestone__in=milestones,
    ).values_list("placement_id", "milestone_id"))
    overdue = []
    for placement in placements:
        missing = [m for m in milestones if placement.start_date <= m.due_date <= placement.end_date
                   and (placement.pk, m.pk) not in submitted]
        if missing:
            overdue.append({"student": placement.student.display_name, "missing": missing})
    return overdue


def advisor_alerts(request):
    overdue = overdue_reports(request.user)
    at_risk = [row for row in advisor_student_rows(request.user, risk="high") if row["approved"] < row["required"]]
    return render(request, "workflows/alerts.html", {"page_title": "Cohort alerts", "advisor_view": True, "overdue": overdue, "at_risk": at_risk})
