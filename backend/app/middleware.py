"""
Custom middleware:

  RateLimitMiddleware  - per-IP fixed-window request limiter (stricter on /login/ & /signup/)  [extra credit]
  AuditLogMiddleware   - records sensitive activity (IP, timestamp, action) to AuditLog         [extra credit]
  RBACMiddleware       - Role-Based Access Control: redirect anonymous users, 403 for wrong role [required]
"""
import time

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.contrib.auth.views import redirect_to_login

from .audit import log_event
from .models import User
from .utils import client_ip, is_api_request

RATE_WINDOW_SECONDS = 60
AUTH_PATHS = ("/login/", "/signup/")
INVITE_PREFIX = "/accept-supervisor-invite/"


class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/static/"):
            return self.get_response(request)

        ip = client_ip(request) or "unknown"
        is_auth_attempt = request.method == "POST" and (
            request.path in AUTH_PATHS or request.path.startswith(INVITE_PREFIX)
        )
        limit = settings.AUTH_RATE_LIMIT_PER_MIN if is_auth_attempt else settings.RATE_LIMIT_PER_MIN
        bucket = int(time.time() // RATE_WINDOW_SECONDS)
        key = f"rl:{'auth' if is_auth_attempt else 'all'}:{ip}:{bucket}"

        if cache.add(key, 1, RATE_WINDOW_SECONDS + 5):
            count = 1
        else:
            try:
                count = cache.incr(key)
            except ValueError:  # key expired between add() and incr()
                cache.add(key, 1, RATE_WINDOW_SECONDS + 5)
                count = 1

        if count > limit:
            retry_after = RATE_WINDOW_SECONDS - int(time.time() % RATE_WINDOW_SECONDS)
            if not request.path.startswith(INVITE_PREFIX):
                log_event(request, "rate_limited", 429)
            if is_api_request(request):
                resp = JsonResponse({"ok": False, "error": "Too many requests. Please slow down."}, status=429)
            else:
                resp = HttpResponse("Too many requests. Please wait a moment and try again.", status=429, content_type="text/plain")
            resp["Retry-After"] = str(retry_after)
            return resp
        return self.get_response(request)


class AuditLogMiddleware:
    UNSAFE = ("POST", "PUT", "PATCH", "DELETE")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        pre_user = request.user if request.user.is_authenticated else None
        pre_name = pre_user.get_username() if pre_user else ""
        response = self.get_response(request)
        try:
            action = self.classify(request, response)
            if action:
                user = request.user if request.user.is_authenticated else pre_user
                username = pre_name
                if action in ("login_failed", "signup_failed"):
                    username = request.POST.get("username", "")[:150]   # attempted name; password is NEVER logged
                log_event(request, action, response.status_code, user=user, username=username)
        except Exception:  # noqa: BLE001
            pass
        return response

    def classify(self, request, response):
        path, method, status = request.path, request.method, response.status_code
        if method == "POST" and path == "/login/":
            return "login_success" if status in (301, 302) else "login_failed"
        if method == "POST" and path == "/signup/":
            return "signup_success" if status in (301, 302) else "signup_failed"
        if method == "POST" and path == "/logout/":
            return "logout"
        if status in (401, 403) and not path.startswith(INVITE_PREFIX):
            return "access_denied"
        if path.startswith("/reports/"):
            return "report_export"
        if path.startswith("/files/"):
            return "file_download"
        if method in self.UNSAFE and path.startswith(("/api/advisor/", "/api/student/", "/advisor/corrections/", "/student/corrections/", "/coordinator/", "/supervisor/")):
            match = getattr(request, "resolver_match", None)
            return (match.url_name if match and match.url_name else path)
        return None


# (path prefix, required role). role=None means "any authenticated user".
RBAC_RULES = (
    ("/student/", User.Role.STUDENT),
    ("/api/student/", User.Role.STUDENT),
    ("/reports/student/", User.Role.STUDENT),
    ("/advisor/", User.Role.ADVISOR),
    ("/api/advisor/", User.Role.ADVISOR),
    ("/reports/advisor/", User.Role.ADVISOR),
    ("/supervisor/", User.Role.SUPERVISOR),
    ("/coordinator/", User.Role.COORDINATOR),
    ("/files/", None),
)


class RBACMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        for prefix, role in RBAC_RULES:
            if not request.path.startswith(prefix):
                continue
            if not request.user.is_authenticated:
                if is_api_request(request):
                    return JsonResponse(
                        {"ok": False, "error": "Authentication required.", "redirect": f"/login/?next={request.path}"},
                        status=401,
                    )
                return redirect_to_login(request.get_full_path())          # unauthenticated -> redirect
            permitted = role is None or request.user.role == role
            if role == User.Role.COORDINATOR and request.user.is_superuser:
                permitted = True
            if not permitted:
                if is_api_request(request):
                    return JsonResponse({"ok": False, "error": "You do not have permission to do that."}, status=403)
                return render(request, "403.html", status=403)             # wrong role -> 403 Forbidden
            break
        return self.get_response(request)
