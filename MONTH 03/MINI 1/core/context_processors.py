from django.conf import settings


def planner_globals(request):
    """Expose live polling settings and pending role approval count globally."""
    pending_approvals_count = 0
    if request.user.is_authenticated and getattr(request.user, "can_approve_roles", False):
        from core.models import User

        pending_approvals_count = User.objects.filter(
            role_approved=False
        ).exclude(requested_role="").count()

    return {
        "APP_TITLE": "VolunteerConnect - Live Shift Planner",
        "LIVE_POLL_INTERVAL_MS": settings.LIVE_POLL_INTERVAL_MS,
        "pending_approvals_count": pending_approvals_count,
    }
