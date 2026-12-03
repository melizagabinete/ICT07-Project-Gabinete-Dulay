import ipaddress

from django.conf import settings


def client_ip(request):
    """Best-effort client IP. X-Forwarded-For is trusted only when explicitly enabled."""
    raw = request.META.get("REMOTE_ADDR", "")
    if settings.TRUST_PROXY_HEADERS:
        xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if xff:
            raw = xff.split(",")[0].strip()
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return None


def is_api_request(request):
    return request.path.startswith("/api/")
