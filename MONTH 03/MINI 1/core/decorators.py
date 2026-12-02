"""Server-side role and approval authorization decorators."""

from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def require_shift_manager(view_func):
    """Allow only approved Zone Leads, Organizers, or Administrators."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.can_manage_shifts:
            raise PermissionDenied("Approved Zone Lead, Organizer, or Admin role required.")
        return view_func(request, *args, **kwargs)

    return _wrapped


def require_coordinator(view_func):
    """Allow only approved Organizers or Administrators."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.can_approve_roles:
            raise PermissionDenied("Approved Organizer or Administrator role required.")
        return view_func(request, *args, **kwargs)

    return _wrapped
