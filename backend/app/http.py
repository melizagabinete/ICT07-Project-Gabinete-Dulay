import json

from django.http import JsonResponse


def ok(**data):
    return JsonResponse({"ok": True, **data})


def fail(message, status=400, errors=None):
    return JsonResponse({"ok": False, "error": message, "errors": errors or {}}, status=status)


def form_fail(form):
    """Standard 400 response for a failed server-side validation."""
    errors = {f: [e["message"] for e in errs] for f, errs in form.errors.get_json_data().items()}
    first_field, first_msgs = next(iter(errors.items()))
    label = "" if first_field == "__all__" else f"{first_field.replace('_', ' ').capitalize()}: "
    return fail(f"{label}{first_msgs[0]}", 400, errors)


def json_body(request):
    """Parse a JSON object body, or return None if it is missing/invalid."""
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None
