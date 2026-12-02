"""Views for VolunteerConnect - Live Shift Planner."""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from core.decorators import require_coordinator, require_shift_manager
from core.forms import (
    AnnouncementForm,
    EventForm,
    LoginForm,
    ShiftForm,
    SignupForm,
    ZoneForm,
)
from core.models import (
    Announcement,
    Attendance,
    AuditLog,
    Event,
    Shift,
    Signup,
    User,
    Volunteer,
    Zone,
)
from core.services import (
    log_audit,
    mark_attendance_record,
    process_role_decision,
    register_user_account,
    signup_for_shift,
    update_shift_capacity,
    withdraw_from_shift,
)


def _filtered_shifts_queryset(params):
    """Apply server-side search and filters to shifts queryset."""
    qs = (
        Shift.objects.select_related("event", "zone", "zone__lead", "created_by")
        .annotate(
            active_signups=Count(
                "signups",
                filter=Q(signups__status=Signup.STATUS_CONFIRMED),
            )
        )
        .order_by("start_time", "code")
    )

    q = (params.get("q") or "").strip()
    zone_id = (params.get("zone") or "").strip()
    event_id = (params.get("event") or "").strip()
    status = (params.get("status") or "").strip()
    only_available = params.get("only_available") in ("1", "true", "on", "yes")

    if q:
        qs = qs.filter(
            Q(title__icontains=q)
            | Q(code__icontains=q)
            | Q(role_required__icontains=q)
            | Q(event__title__icontains=q)
            | Q(zone__name__icontains=q)
        )
    if zone_id.isdigit():
        qs = qs.filter(zone_id=int(zone_id))
    if event_id.isdigit():
        qs = qs.filter(event_id=int(event_id))
    if status in {c[0] for c in Shift.STATUS_CHOICES}:
        qs = qs.filter(status=status)
    if only_available:
        qs = qs.filter(status=Shift.STATUS_OPEN)

    return qs


def _serialize_shift(shift: Shift, my_shift_ids: set[int]) -> dict:
    confirmed = getattr(shift, "active_signups", None)
    if confirmed is None:
        confirmed = shift.confirmed_count
    vacancies = max(0, shift.capacity - confirmed)
    fill_pct = min(100, int((confirmed / shift.capacity) * 100)) if shift.capacity > 0 else 100
    local_start = timezone.localtime(shift.start_time)
    local_end = timezone.localtime(shift.end_time)

    return {
        "id": shift.id,
        "code": shift.code,
        "title": shift.title,
        "role_required": shift.role_required,
        "event_id": shift.event_id,
        "event_title": shift.event.title,
        "event_code": shift.event.code,
        "zone_id": shift.zone_id,
        "zone_name": shift.zone.name,
        "zone_code": shift.zone.code,
        "zone_color": shift.zone.color,
        "start_iso": local_start.isoformat(),
        "start_display": local_start.strftime("%b %d, %I:%M %p"),
        "end_display": local_end.strftime("%I:%M %p"),
        "capacity": shift.capacity,
        "confirmed": confirmed,
        "vacancies": vacancies,
        "fill_pct": fill_pct,
        "status": shift.status,
        "status_label": shift.get_status_display(),
        "version": shift.version,
        "is_signed_up": shift.id in my_shift_ids,
    }


def landing_view(request):
    """Role-based entry screen with floating visuals and live shift preview."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    featured_shifts = _filtered_shifts_queryset({})[:6]
    total_vacancies = sum(max(0, s.capacity - s.active_signups) for s in featured_shifts)
    stats = {
        "open_shifts": Shift.objects.filter(status=Shift.STATUS_OPEN).count(),
        "active_volunteers": Volunteer.objects.filter(is_active_roster=True).count(),
        "zones_count": Zone.objects.count(),
        "total_vacancies": total_vacancies,
    }
    return render(
        request,
        "core/landing.html",
        {
            "featured_shifts": featured_shifts,
            "stats": stats,
        },
    )


def signup_view(request):
    """Public role-aware signup screen."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = SignupForm(request.POST)
        if form.is_valid():
            user = register_user_account(
                username=form.cleaned_data["username"],
                email=form.cleaned_data["email"],
                full_name=form.cleaned_data["full_name"],
                password=form.cleaned_data["password"],
                requested_role=form.cleaned_data["requested_role"],
                skills=form.cleaned_data["skills"],
                availability_note=form.cleaned_data["availability_note"],
            )
            login(request, user)
            if user.has_pending_role_request:
                messages.info(
                    request,
                    f"Welcome {user.display_name}! Your Volunteer access is active now; "
                    f"your {user.get_requested_role_display()} request is awaiting coordinator approval.",
                )
            else:
                messages.success(
                    request,
                    f"Account created! Welcome to VolunteerConnect, {user.display_name}.",
                )
            return redirect("dashboard")
    else:
        form = SignupForm()

    return render(request, "core/signup.html", {"form": form})


def login_view(request):
    """Role-based login screen with demo credential quick-fill support."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            messages.success(request, f"Signed in as {user.display_name} ({user.get_role_display()}).")
            next_url = request.GET.get("next") or "dashboard"
            return redirect(next_url)
    else:
        form = LoginForm(request)

    return render(request, "core/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "You have been signed out safely.")
    return redirect("landing")


@login_required
def dashboard_view(request):
    """Main Live Shift Planner workspace."""
    shifts_qs = _filtered_shifts_queryset(request.GET)
    shifts = list(shifts_qs)

    volunteer, _ = Volunteer.objects.get_or_create(user=request.user)
    my_signups = list(
        Signup.objects.select_related("shift", "shift__zone", "shift__event", "attendance")
        .filter(volunteer=volunteer, status=Signup.STATUS_CONFIRMED)
        .order_by("shift__start_time")
    )
    my_shift_ids = {s.shift_id for s in my_signups}

    for s in shifts:
        s.is_signed_up = s.id in my_shift_ids
        s.live_vacancies = max(0, s.capacity - s.active_signups)
        s.live_fill_pct = min(100, int((s.active_signups / s.capacity) * 100)) if s.capacity > 0 else 100

    all_shifts = Shift.objects.annotate(
        active_signups=Count("signups", filter=Q(signups__status=Signup.STATUS_CONFIRMED))
    )
    total_open = sum(1 for x in all_shifts if x.status == Shift.STATUS_OPEN)
    total_vacancies = sum(max(0, x.capacity - x.active_signups) for x in all_shifts if x.status != Shift.STATUS_CANCELLED)

    announcements = Announcement.objects.select_related("zone", "event", "created_by")[:6]
    recent_audits = AuditLog.objects.all()[:6]

    return render(
        request,
        "core/dashboard.html",
        {
            "shifts": shifts,
            "my_signups": my_signups,
            "my_shift_ids": my_shift_ids,
            "zones": Zone.objects.all(),
            "events": Event.objects.filter(status=Event.STATUS_ACTIVE),
            "status_choices": Shift.STATUS_CHOICES,
            "announcements": announcements,
            "recent_audits": recent_audits,
            "filters": {
                "q": request.GET.get("q", ""),
                "zone": request.GET.get("zone", ""),
                "event": request.GET.get("event", ""),
                "status": request.GET.get("status", ""),
                "only_available": request.GET.get("only_available", ""),
            },
            "metrics": {
                "total_shifts": all_shifts.count(),
                "open_shifts": total_open,
                "total_vacancies": total_vacancies,
                "my_confirmed": len(my_signups),
            },
            "server_synced_at": timezone.localtime(timezone.now()).strftime("%H:%M:%S"),
        },
    )


@login_required
def shift_detail_view(request, shift_id: int):
    """Detailed shift view with confirmed roster, attendance marking, and capacity editor."""
    shift = get_object_or_404(
        Shift.objects.select_related("event", "zone", "zone__lead", "created_by"),
        pk=shift_id,
    )
    confirmed_signups = (
        Signup.objects.select_related("volunteer", "volunteer__user", "attendance")
        .filter(shift=shift, status=Signup.STATUS_CONFIRMED)
        .order_by("signed_up_at")
    )
    volunteer, _ = Volunteer.objects.get_or_create(user=request.user)
    user_signed_up = confirmed_signups.filter(volunteer=volunteer).exists()
    shift_audits = AuditLog.objects.filter(entity_type="Shift", entity_id=shift.code)[:10]

    can_edit_this_shift = request.user.is_organizer or (
        request.user.is_zone_lead and shift.zone.lead_id == request.user.id
    )

    return render(
        request,
        "core/shift_detail.html",
        {
            "shift": shift,
            "confirmed_signups": confirmed_signups,
            "user_signed_up": user_signed_up,
            "can_edit_this_shift": can_edit_this_shift,
            "attendance_choices": Attendance.STATUS_CHOICES,
            "shift_audits": shift_audits,
        },
    )


@require_shift_manager
def shift_create_view(request):
    """Create and publish a new shift."""
    if request.method == "POST":
        form = ShiftForm(request.POST)
        if form.is_valid():
            shift = form.save(commit=False)
            if request.user.is_zone_lead and shift.zone.lead_id != request.user.id:
                messages.error(request, "Zone Leads may only create shifts inside their assigned zone.")
                return render(request, "core/shift_form.html", {"form": form, "mode": "create"})
            shift.created_by = request.user
            shift.sync_status_from_occupancy()
            shift.save()
            log_audit(
                action="SHIFT_CREATED",
                actor=request.user,
                entity_type="Shift",
                entity_id=shift.code,
                new_state={
                    "title": shift.title,
                    "zone": shift.zone.code,
                    "capacity": shift.capacity,
                    "status": shift.status,
                },
                result=AuditLog.RESULT_SUCCESS,
                reason="New shift published",
            )
            messages.success(request, f"Published shift {shift.code}: {shift.title}.")
            return redirect("shift_detail", shift_id=shift.id)
    else:
        form = ShiftForm()
        if request.user.is_zone_lead:
            form.fields["zone"].queryset = Zone.objects.filter(lead=request.user)

    return render(request, "core/shift_form.html", {"form": form, "mode": "create"})


@require_shift_manager
def shift_edit_view(request, shift_id: int):
    """Edit an existing shift."""
    shift = get_object_or_404(Shift.objects.select_related("zone"), pk=shift_id)
    if request.user.is_zone_lead and shift.zone.lead_id != request.user.id:
        raise PermissionDenied("Zone Leads can only edit shifts in their assigned zone.")

    old_snapshot = {
        "title": shift.title,
        "capacity": shift.capacity,
        "status": shift.status,
    }

    if request.method == "POST":
        form = ShiftForm(request.POST, instance=shift)
        if form.is_valid():
            updated = form.save(commit=False)
            confirmed = shift.confirmed_count
            if updated.capacity < confirmed:
                form.add_error(
                    "capacity",
                    f"Cannot reduce capacity below current confirmed count ({confirmed}).",
                )
            else:
                updated.sync_status_from_occupancy()
                updated.version += 1
                updated.save()
                log_audit(
                    action="SHIFT_UPDATED",
                    actor=request.user,
                    entity_type="Shift",
                    entity_id=updated.code,
                    old_state=old_snapshot,
                    new_state={
                        "title": updated.title,
                        "capacity": updated.capacity,
                        "status": updated.status,
                    },
                    result=AuditLog.RESULT_SUCCESS,
                    reason="Shift details updated",
                )
                messages.success(request, f"Saved changes to {updated.code}.")
                return redirect("shift_detail", shift_id=updated.id)
    else:
        form = ShiftForm(instance=shift)

    return render(request, "core/shift_form.html", {"form": form, "mode": "edit", "shift": shift})


@login_required
@require_POST
def shift_signup_action(request, shift_id: int):
    """Sign up current user for a shift (supports both AJAX JSON and form POST)."""
    idempotency_key = request.POST.get("idempotency_key") or request.headers.get("X-Idempotency-Key")
    notes = request.POST.get("notes", "")
    result = signup_for_shift(
        user=request.user,
        shift_id=shift_id,
        idempotency_key=idempotency_key,
        notes=notes,
    )

    wants_json = request.headers.get("X-Requested-With") == "XMLHttpRequest" or "application/json" in request.headers.get("Accept", "")
    if wants_json:
        return JsonResponse(
            {"ok": result.ok, "message": result.message, "data": result.data},
            status=result.status_code,
        )

    if result.ok:
        messages.success(request, result.message)
    else:
        messages.error(request, result.message)
    return redirect(request.POST.get("next") or "dashboard")


@login_required
@require_POST
def shift_withdraw_action(request, shift_id: int):
    """Withdraw current user from a shift."""
    result = withdraw_from_shift(user=request.user, shift_id=shift_id)
    wants_json = request.headers.get("X-Requested-With") == "XMLHttpRequest" or "application/json" in request.headers.get("Accept", "")
    if wants_json:
        return JsonResponse(
            {"ok": result.ok, "message": result.message, "data": result.data},
            status=result.status_code,
        )

    if result.ok:
        messages.info(request, result.message)
    else:
        messages.error(request, result.message)
    return redirect(request.POST.get("next") or "dashboard")


@login_required
@require_POST
def shift_capacity_action(request, shift_id: int):
    """Adjust shift capacity mid-session with optimistic version & confirmation checks."""
    try:
        new_capacity = int(request.POST.get("capacity", "0"))
    except ValueError:
        messages.error(request, "Capacity must be a valid integer.")
        return redirect("shift_detail", shift_id=shift_id)

    expected_ver_raw = request.POST.get("version")
    expected_version = int(expected_ver_raw) if (expected_ver_raw and expected_ver_raw.isdigit()) else None

    result = update_shift_capacity(
        actor=request.user,
        shift_id=shift_id,
        new_capacity=new_capacity,
        expected_version=expected_version,
    )
    if result.ok:
        messages.success(request, result.message)
    else:
        messages.error(request, result.message)
    return redirect("shift_detail", shift_id=shift_id)


@login_required
@require_POST
def attendance_mark_action(request, signup_id: int):
    """Mark attendance for a confirmed volunteer."""
    new_status = request.POST.get("status", "")
    remarks = request.POST.get("remarks", "")
    result = mark_attendance_record(
        actor=request.user,
        signup_id=signup_id,
        new_status=new_status,
        remarks=remarks,
    )
    if result.ok:
        messages.success(request, result.message)
    else:
        messages.error(request, result.message)

    next_url = request.POST.get("next") or "dashboard"
    return redirect(next_url)


@require_coordinator
def coordinator_panel_view(request):
    """Coordinator hub: role approvals, event creation, zone creation, announcements."""
    event_form = EventForm(prefix="event")
    zone_form = ZoneForm(prefix="zone")
    announcement_form = AnnouncementForm(prefix="notice")

    if request.method == "POST":
        action_type = request.POST.get("form_type")
        if action_type == "event":
            event_form = EventForm(request.POST, prefix="event")
            if event_form.is_valid():
                ev = event_form.save(commit=False)
                ev.organizer = request.user
                ev.save()
                log_audit(
                    action="EVENT_CREATED",
                    actor=request.user,
                    entity_type="Event",
                    entity_id=ev.code,
                    new_state={"title": ev.title, "date": str(ev.event_date)},
                    result=AuditLog.RESULT_SUCCESS,
                    reason="Event created from Coordinator Hub",
                )
                messages.success(request, f"Created event {ev.code}: {ev.title}.")
                return redirect("coordinator_panel")
        elif action_type == "zone":
            zone_form = ZoneForm(request.POST, prefix="zone")
            if zone_form.is_valid():
                zn = zone_form.save()
                log_audit(
                    action="ZONE_CREATED",
                    actor=request.user,
                    entity_type="Zone",
                    entity_id=zn.code,
                    new_state={"name": zn.name, "area": zn.location_area},
                    result=AuditLog.RESULT_SUCCESS,
                    reason="Zone created from Coordinator Hub",
                )
                messages.success(request, f"Created zone {zn.code}: {zn.name}.")
                return redirect("coordinator_panel")
        elif action_type == "notice":
            announcement_form = AnnouncementForm(request.POST, prefix="notice")
            if announcement_form.is_valid():
                ann = announcement_form.save(commit=False)
                ann.created_by = request.user
                ann.save()
                log_audit(
                    action="ANNOUNCEMENT_POSTED",
                    actor=request.user,
                    entity_type="Announcement",
                    entity_id=ann.code,
                    new_state={"title": ann.title, "priority": ann.priority},
                    result=AuditLog.RESULT_SUCCESS,
                    reason="Live announcement broadcast",
                )
                messages.success(request, f"Broadcasted announcement {ann.code}.")
                return redirect("coordinator_panel")

    pending_users = User.objects.filter(role_approved=False).exclude(requested_role="").order_by("created_at")
    all_users = User.objects.select_related("volunteer_profile").order_by("-created_at")[:25]

    return render(
        request,
        "core/coordinator_panel.html",
        {
            "event_form": event_form,
            "zone_form": zone_form,
            "announcement_form": announcement_form,
            "pending_users": pending_users,
            "all_users": all_users,
            "events": Event.objects.all(),
            "zones": Zone.objects.select_related("lead").all(),
        },
    )


@require_coordinator
@require_POST
def role_decision_action(request, user_id: int):
    """Approve or reject a user's elevated role request."""
    decision = request.POST.get("decision", "")
    result = process_role_decision(actor=request.user, target_user_id=user_id, decision=decision)
    if result.ok:
        messages.success(request, result.message)
    else:
        messages.error(request, result.message)
    return redirect("coordinator_panel")


@login_required
def audit_logs_view(request):
    """Audit history viewer showing actor, action, timestamp, old/new states and result."""
    logs = AuditLog.objects.select_related("actor").all()

    result_filter = (request.GET.get("result") or "").strip()
    action_filter = (request.GET.get("action") or "").strip()
    q = (request.GET.get("q") or "").strip()

    if result_filter in {c[0] for c in AuditLog.RESULT_CHOICES}:
        logs = logs.filter(result=result_filter)
    if action_filter:
        logs = logs.filter(action__icontains=action_filter)
    if q:
        logs = logs.filter(
            Q(actor_username__icontains=q)
            | Q(entity_id__icontains=q)
            | Q(reason__icontains=q)
            | Q(action__icontains=q)
        )

    return render(
        request,
        "core/audit_logs.html",
        {
            "logs": logs[:100],
            "result_choices": AuditLog.RESULT_CHOICES,
            "filters": {"result": result_filter, "action": action_filter, "q": q},
        },
    )


@login_required
def profile_view(request):
    """User profile & skills editor with role approval badge."""
    volunteer, _ = Volunteer.objects.get_or_create(user=request.user)
    if request.method == "POST":
        full_name = (request.POST.get("full_name") or "").strip()[:120]
        skills = (request.POST.get("skills") or "").strip()[:250]
        availability = (request.POST.get("availability_note") or "").strip()[:200]
        if full_name:
            request.user.full_name = full_name
            request.user.save(update_fields=["full_name", "updated_at"])
        volunteer.skills = skills
        volunteer.availability_note = availability
        volunteer.save(update_fields=["skills", "availability_note", "updated_at"])
        messages.success(request, "Profile updated.")
        return redirect("profile")

    completed_count = Signup.objects.filter(
        volunteer=volunteer,
        status=Signup.STATUS_CONFIRMED,
        attendance__status=Attendance.STATUS_COMPLETED,
    ).count()

    return render(
        request,
        "core/profile.html",
        {
            "volunteer": volunteer,
            "completed_count": completed_count,
        },
    )


@require_GET
def live_state_api(request):
    """Live polling JSON endpoint powering two-browser real-time freshness."""
    shifts = list(_filtered_shifts_queryset(request.GET))
    my_shift_ids: set[int] = set()

    if request.user.is_authenticated:
        volunteer = getattr(request.user, "volunteer_profile", None)
        if volunteer:
            my_shift_ids = set(
                Signup.objects.filter(
                    volunteer=volunteer, status=Signup.STATUS_CONFIRMED
                ).values_list("shift_id", flat=True)
            )

    serialized_shifts = [_serialize_shift(s, my_shift_ids) for s in shifts]
    announcements = [
        {
            "code": a.code,
            "title": a.title,
            "message": a.message,
            "priority": a.priority,
            "priority_label": a.get_priority_display(),
            "zone_name": a.zone.name if a.zone else "All Zones",
            "created_at": timezone.localtime(a.created_at).strftime("%H:%M:%S"),
        }
        for a in Announcement.objects.select_related("zone")[:5]
    ]

    all_shifts = Shift.objects.annotate(
        active_signups=Count("signups", filter=Q(signups__status=Signup.STATUS_CONFIRMED))
    )
    open_shifts = sum(1 for x in all_shifts if x.status == Shift.STATUS_OPEN)
    total_vacancies = sum(
        max(0, x.capacity - x.active_signups)
        for x in all_shifts
        if x.status != Shift.STATUS_CANCELLED
    )

    recent_audits = [
        {
            "action": log.action,
            "actor": log.actor_username,
            "entity": f"{log.entity_type}:{log.entity_id}",
            "result": log.result,
            "reason": log.reason,
            "time": timezone.localtime(log.created_at).strftime("%H:%M:%S"),
        }
        for log in AuditLog.objects.all()[:6]
    ]

    return JsonResponse(
        {
            "server_time": timezone.localtime(timezone.now()).strftime("%H:%M:%S"),
            "server_iso": timezone.now().isoformat(),
            "metrics": {
                "total_shifts": all_shifts.count(),
                "open_shifts": open_shifts,
                "total_vacancies": total_vacancies,
                "my_confirmed": len(my_shift_ids),
            },
            "shifts": serialized_shifts,
            "announcements": announcements,
            "recent_audits": recent_audits,
        }
    )


def custom_403(request, exception=None):
    return render(request, "403.html", status=403)


def custom_404(request, exception=None):
    return render(request, "404.html", status=404)


def custom_500(request):
    return render(request, "500.html", status=500)
