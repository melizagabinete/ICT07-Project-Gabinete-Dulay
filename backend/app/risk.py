"""Pure-Python risk classification (no Django imports, so it is trivially unit-testable)."""
from datetime import date


def risk_for(required, approved, start, end, last_log_date, today=None):
    """
    Return one of: 'completed', 'low', 'medium', 'high'.

    gap  = share of the placement period already elapsed  -  share of hours approved
    idle = days since the student's last log (or since start if none)

    HIGH   : period is over but hours are short, OR gap > 25 %, OR idle >= 7 days
    MEDIUM : gap > 10 %, OR idle >= 4 days
    LOW    : otherwise
    """
    today = today or date.today()
    if required and approved >= required:
        return "completed"
    if today < start:
        return "low"
    total_days = max((end - start).days, 1)
    elapsed = min(max((today - start).days, 0), total_days) / total_days
    progress = (approved / required) if required else 0
    gap = elapsed - progress
    idle = (today - (last_log_date or start)).days

    if today > end or gap > 0.25 or idle >= 7:
        return "high"
    if gap > 0.10 or idle >= 4:
        return "medium"
    return "low"
