import logging

from .utils import client_ip

logger = logging.getLogger(__name__)


def log_event(request, action, status_code, user=None, username=""):
    """Write one row to the security log. Never raises: auditing must not break a request."""
    try:
        from .models import AuditLog  # imported lazily so settings load order is safe

        AuditLog.objects.create(
            user=user if (user is not None and getattr(user, "pk", None)) else None,
            username=(username or (user.get_username() if user is not None and getattr(user, "pk", None) else ""))[:150],
            ip_address=client_ip(request),
            action=action[:80],
            method=request.method[:10],
            path=request.path[:255],
            status_code=status_code,
        )
    except Exception:  # noqa: BLE001
        logger.exception("Failed to write audit log entry")
