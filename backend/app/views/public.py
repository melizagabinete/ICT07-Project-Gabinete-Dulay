from django.contrib.auth import login, logout
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from ..forms import LoginForm, SignupForm
from ..models import User
from ..utils import is_api_request


def _home_for(user):
    if user.is_superuser or user.role == User.Role.COORDINATOR:
        return "coordinator_dashboard"
    return {
        User.Role.ADVISOR: "advisor_dashboard",
        User.Role.SUPERVISOR: "supervisor_dashboard",
    }.get(user.role, "student_dashboard")


def landing(request):
    return render(request, "landing.html")


@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect(_home_for(request.user))
    form = LoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.get_user())
        nxt = request.POST.get("next") or request.GET.get("next") or ""
        if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            return redirect(nxt)
        return redirect(_home_for(form.get_user()))
    return render(request, "auth/login.html", {"form": form, "next": request.GET.get("next", "")})


@require_http_methods(["GET", "POST"])
def signup_view(request):
    if request.user.is_authenticated:
        return redirect(_home_for(request.user))
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect(_home_for(user))
    return render(request, "auth/signup.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("landing")


def dashboard_redirect(request):
    if not request.user.is_authenticated:
        return redirect("login")
    return redirect(_home_for(request.user))


# ---- error pages -------------------------------------------------------------------------
def csrf_failure(request, reason=""):
    if is_api_request(request):
        return JsonResponse({"ok": False, "error": "Your session security token is invalid or expired. Refresh the page."}, status=403)
    return render(request, "403.html", {"csrf": True}, status=403)


def forbidden(request, exception=None):
    return render(request, "403.html", status=403)


def not_found(request, exception=None):
    return render(request, "404.html", status=404)
