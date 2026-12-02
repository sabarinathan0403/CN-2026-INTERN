"""Transactional business services with concurrency safety and audit logging."""

from dataclasses import dataclass, field
from typing import Any, Optional
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import (
    Announcement,
    Attendance,
    AuditLog,
    Shift,
    Signup,
    User,
    Volunteer,
)


@dataclass
class ServiceResult:
    ok: bool
    message: str
    status_code: int = 200
    data: dict[str, Any] = field(default_factory=dict)


def log_audit(
    *,
    action: str,
    actor: Optional[User],
    entity_type: str,
    entity_id: str,
    old_state: Optional[dict[str, Any]] = None,
    new_state: Optional[dict[str, Any]] = None,
    result: str = AuditLog.RESULT_SUCCESS,
    reason: str = "",
) -> AuditLog:
    """Create an immutable audit entry."""
    return AuditLog.objects.create(
        action=action,
        actor=actor if (actor and actor.is_authenticated) else None,
        actor_username=actor.username if (actor and actor.is_authenticated) else "anonymous",
        entity_type=entity_type,
        entity_id=str(entity_id),
        old_state=old_state or {},
        new_state=new_state or {},
        result=result,
        reason=reason[:255],
    )


def register_user_account(
    *,
    username: str,
    email: str,
    full_name: str,
    password: str,
    requested_role: str,
    skills: str,
    availability_note: str,
) -> User:
    """Create user, volunteer profile, and initial audit log atomically."""
    palette = ["#0ea5e9", "#10b981", "#6366f1", "#f59e0b", "#ec4899", "#14b8a6"]
    avatar_color = palette[len(username) % len(palette)]

    with transaction.atomic():
        if requested_role in (User.ROLE_ZONE_LEAD, User.ROLE_ORGANIZER):
            active_role = User.ROLE_VOLUNTEER
            pending_role = requested_role
            approved = False
        else:
            active_role = User.ROLE_VOLUNTEER
            pending_role = ""
            approved = True

        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            full_name=full_name,
            role=active_role,
            requested_role=pending_role,
            role_approved=approved,
            avatar_color=avatar_color,
        )
        volunteer = Volunteer.objects.create(
            user=user,
            skills=skills or "Event Operations, Crowd Support",
            availability_note=availability_note or "Flexible",
        )
        log_audit(
            action="USER_REGISTERED",
            actor=user,
            entity_type="User",
            entity_id=user.username,
            old_state={},
            new_state={
                "role": user.role,
                "requested_role": user.requested_role,
                "role_approved": user.role_approved,
                "volunteer_code": volunteer.volunteer_code,
            },
            result=AuditLog.RESULT_SUCCESS,
            reason="Self-service registration completed",
        )
        return user


def signup_for_shift(
    *,
    user: User,
    shift_id: int,
    idempotency_key: Optional[str] = None,
    notes: str = "",
) -> ServiceResult:
    """Atomically assign a volunteer to a shift with overlap, capacity, and idempotency guards."""
    if not user.is_authenticated:
        return ServiceResult(False, "Authentication required.", 401)

    volunteer, _ = Volunteer.objects.get_or_create(user=user)
    if not volunteer.is_active_roster:
        log_audit(
            action="SHIFT_SIGNUP",
            actor=user,
            entity_type="Shift",
            entity_id=str(shift_id),
            result=AuditLog.RESULT_REJECTED,
            reason="Volunteer roster status is inactive",
        )
        return ServiceResult(False, "Your volunteer roster profile is currently inactive.", 403)

    if idempotency_key:
        existing_idem = Signup.objects.filter(
            idempotency_key=idempotency_key,
            volunteer=volunteer,
            shift_id=shift_id,
            status=Signup.STATUS_CONFIRMED,
        ).first()
        if existing_idem:
            return ServiceResult(
                True,
                "Already confirmed (idempotent request safely deduplicated).",
                200,
                {"signup_code": existing_idem.code, "idempotent_replay": True},
            )

    conflict_reason = None
    conflict_code = 409

    try:
        with transaction.atomic():
            locked_volunteer = Volunteer.objects.select_for_update().get(pk=volunteer.pk)
            shift = Shift.objects.select_for_update().select_related("event", "zone").get(pk=shift_id)

            if shift.event.status != "ACTIVE" or shift.status in (Shift.STATUS_CLOSED, Shift.STATUS_CANCELLED):
                conflict_reason = f"Shift {shift.code} is currently {shift.get_status_display()}."
                raise ValueError("SHIFT_NOT_OPEN")

            already_signed = Signup.objects.filter(
                shift=shift,
                volunteer=locked_volunteer,
                status=Signup.STATUS_CONFIRMED,
            ).exists()
            if already_signed:
                conflict_reason = f"You are already confirmed for {shift.code}."
                raise ValueError("DUPLICATE_SIGNUP")

            confirmed_count = Signup.objects.filter(shift=shift, status=Signup.STATUS_CONFIRMED).count()
            if confirmed_count >= shift.capacity:
                conflict_reason = f"Shift {shift.code} has reached full capacity ({shift.capacity}/{shift.capacity})."
                raise ValueError("CAPACITY_EXCEEDED")

            clashing_signup = (
                Signup.objects.select_related("shift")
                .filter(
                    volunteer=locked_volunteer,
                    status=Signup.STATUS_CONFIRMED,
                    shift__start_time__lt=shift.end_time,
                    shift__end_time__gt=shift.start_time,
                )
                .exclude(shift=shift)
                .first()
            )
            if clashing_signup:
                local_start = timezone.localtime(clashing_signup.shift.start_time).strftime("%H:%M")
                local_end = timezone.localtime(clashing_signup.shift.end_time).strftime("%H:%M")
                conflict_reason = (
                    f"Time overlap detected with {clashing_signup.shift.code} "
                    f"({clashing_signup.shift.title}, {local_start}-{local_end})."
                )
                raise ValueError("OVERLAPPING_SHIFT")

            old_shift_state = {
                "confirmed": confirmed_count,
                "vacancies": max(0, shift.capacity - confirmed_count),
                "status": shift.status,
            }

            signup = Signup.objects.create(
                shift=shift,
                volunteer=locked_volunteer,
                status=Signup.STATUS_CONFIRMED,
                idempotency_key=idempotency_key or None,
                notes=notes[:250],
            )
            Attendance.objects.create(signup=signup, status=Attendance.STATUS_PENDING)

            shift.sync_status_from_occupancy()
            shift.version += 1
            shift.save(update_fields=["status", "version", "updated_at"])

            new_confirmed = confirmed_count + 1
            log_audit(
                action="SHIFT_SIGNUP",
                actor=user,
                entity_type="Shift",
                entity_id=shift.code,
                old_state=old_shift_state,
                new_state={
                    "confirmed": new_confirmed,
                    "vacancies": max(0, shift.capacity - new_confirmed),
                    "status": shift.status,
                    "signup_code": signup.code,
                },
                result=AuditLog.RESULT_SUCCESS,
                reason=f"Confirmed {locked_volunteer.volunteer_code} for {shift.code}",
            )

            return ServiceResult(
                True,
                f"Confirmed for {shift.code} ({shift.title})!",
                201,
                {
                    "signup_code": signup.code,
                    "shift_code": shift.code,
                    "vacancies": max(0, shift.capacity - new_confirmed),
                },
            )

    except Shift.DoesNotExist:
        return ServiceResult(False, "Shift not found.", 404)
    except ValueError as exc:
        log_audit(
            action="SHIFT_SIGNUP",
            actor=user,
            entity_type="Shift",
            entity_id=str(shift_id),
            result=AuditLog.RESULT_CONFLICT,
            reason=conflict_reason or str(exc),
        )
        return ServiceResult(False, conflict_reason or "Conflict prevented signup.", conflict_code)
    except IntegrityError:
        log_audit(
            action="SHIFT_SIGNUP",
            actor=user,
            entity_type="Shift",
            entity_id=str(shift_id),
            result=AuditLog.RESULT_CONFLICT,
            reason="Database constraint prevented duplicate concurrent signup",
        )
        return ServiceResult(False, "Duplicate or racing signup blocked by database constraint.", 409)


def withdraw_from_shift(*, user: User, shift_id: int) -> ServiceResult:
    """Allow a volunteer to withdraw from a confirmed shift and reopen capacity."""
    if not user.is_authenticated:
        return ServiceResult(False, "Authentication required.", 401)

    volunteer = getattr(user, "volunteer_profile", None)
    if not volunteer:
        return ServiceResult(False, "Volunteer profile not found.", 404)

    with transaction.atomic():
        try:
            shift = Shift.objects.select_for_update().get(pk=shift_id)
        except Shift.DoesNotExist:
            return ServiceResult(False, "Shift not found.", 404)

        signup = Signup.objects.filter(
            shift=shift, volunteer=volunteer, status=Signup.STATUS_CONFIRMED
        ).first()
        if not signup:
            log_audit(
                action="SHIFT_WITHDRAW",
                actor=user,
                entity_type="Shift",
                entity_id=shift.code,
                result=AuditLog.RESULT_REJECTED,
                reason="No active confirmed signup found to withdraw",
            )
            return ServiceResult(False, "You do not have an active signup for this shift.", 404)

        old_confirmed = Signup.objects.filter(shift=shift, status=Signup.STATUS_CONFIRMED).count()
        old_state = {"confirmed": old_confirmed, "status": shift.status, "signup_code": signup.code}

        signup.status = Signup.STATUS_CANCELLED
        signup.save(update_fields=["status", "updated_at"])

        shift.sync_status_from_occupancy()
        shift.version += 1
        shift.save(update_fields=["status", "version", "updated_at"])

        new_confirmed = max(0, old_confirmed - 1)
        log_audit(
            action="SHIFT_WITHDRAW",
            actor=user,
            entity_type="Shift",
            entity_id=shift.code,
            old_state=old_state,
            new_state={
                "confirmed": new_confirmed,
                "vacancies": max(0, shift.capacity - new_confirmed),
                "status": shift.status,
            },
            result=AuditLog.RESULT_SUCCESS,
            reason=f"Withdrawn {volunteer.volunteer_code} from {shift.code}",
        )
        return ServiceResult(True, f"Withdrawn from {shift.code}. Seat released to live roster.", 200)


def update_shift_capacity(
    *,
    actor: User,
    shift_id: int,
    new_capacity: int,
    expected_version: Optional[int] = None,
    notify_announcement: bool = True,
) -> ServiceResult:
    """Safely update shift capacity mid-session while preserving audit history."""
    if not actor.is_authenticated or not actor.can_manage_shifts:
        log_audit(
            action="CAPACITY_UPDATED",
            actor=actor,
            entity_type="Shift",
            entity_id=str(shift_id),
            result=AuditLog.RESULT_REJECTED,
            reason="Unauthorized actor attempted capacity update",
        )
        return ServiceResult(False, "Permission denied: approved coordinator role required.", 403)

    if new_capacity < 1:
        return ServiceResult(False, "Capacity must be at least 1.", 400)

    error_msg = None
    error_code = 409

    try:
        with transaction.atomic():
            shift = Shift.objects.select_for_update().select_related("zone", "event").get(pk=shift_id)

            if actor.is_zone_lead and shift.zone.lead_id != actor.id:
                error_msg = f"Zone Leads may only modify shifts in their assigned zone ({shift.zone.code})."
                error_code = 403
                raise ValueError("ZONE_SCOPE_DENIED")

            if expected_version is not None and shift.version != expected_version:
                error_msg = (
                    f"Version conflict on {shift.code}: expected v{expected_version}, "
                    f"found v{shift.version}. Refresh to load latest state."
                )
                error_code = 409
                raise ValueError("VERSION_CONFLICT")

            confirmed_count = Signup.objects.filter(shift=shift, status=Signup.STATUS_CONFIRMED).count()
            if new_capacity < confirmed_count:
                error_msg = (
                    f"Cannot lower capacity to {new_capacity}: {confirmed_count} volunteers are already confirmed. "
                    f"Keep capacity >= {confirmed_count} or reassign volunteers first."
                )
                error_code = 409
                raise ValueError("CAPACITY_BELOW_CONFIRMED")

            old_state = {
                "capacity": shift.capacity,
                "confirmed": confirmed_count,
                "status": shift.status,
                "version": shift.version,
            }

            shift.capacity = new_capacity
            shift.sync_status_from_occupancy()
            shift.version += 1
            shift.save(update_fields=["capacity", "status", "version", "updated_at"])

            new_state = {
                "capacity": shift.capacity,
                "confirmed": confirmed_count,
                "status": shift.status,
                "version": shift.version,
            }

            log_audit(
                action="CAPACITY_UPDATED",
                actor=actor,
                entity_type="Shift",
                entity_id=shift.code,
                old_state=old_state,
                new_state=new_state,
                result=AuditLog.RESULT_SUCCESS,
                reason=f"Capacity adjusted from {old_state['capacity']} to {new_capacity}",
            )

            if notify_announcement and old_state["capacity"] != new_capacity:
                Announcement.objects.create(
                    title=f"Capacity Update: {shift.code} ({shift.title})",
                    message=(
                        f"Capacity adjusted from {old_state['capacity']} to {new_capacity} seats "
                        f"by {actor.display_name}. Current vacancies: {max(0, new_capacity - confirmed_count)}."
                    ),
                    priority=Announcement.PRIORITY_SCHEDULE,
                    event=shift.event,
                    zone=shift.zone,
                    created_by=actor,
                )

            return ServiceResult(
                True,
                f"Updated {shift.code} capacity to {new_capacity} (v{shift.version}).",
                200,
                new_state,
            )
    except Shift.DoesNotExist:
        return ServiceResult(False, "Shift not found.", 404)
    except ValueError:
        log_audit(
            action="CAPACITY_UPDATED",
            actor=actor,
            entity_type="Shift",
            entity_id=str(shift_id),
            result=AuditLog.RESULT_REJECTED if error_code == 403 else AuditLog.RESULT_CONFLICT,
            reason=error_msg or "Capacity update failed",
        )
        return ServiceResult(False, error_msg or "Capacity update rejected.", error_code)


def process_role_decision(*, actor: User, target_user_id: int, decision: str) -> ServiceResult:
    """Approve or reject a pending elevated role request."""
    if not actor.is_authenticated or not actor.can_approve_roles:
        log_audit(
            action="ROLE_DECISION",
            actor=actor,
            entity_type="User",
            entity_id=str(target_user_id),
            result=AuditLog.RESULT_REJECTED,
            reason="Unauthorized role approval attempt",
        )
        return ServiceResult(False, "Only approved Organizers or Admins can approve roles.", 403)

    with transaction.atomic():
        try:
            target = User.objects.select_for_update().get(pk=target_user_id)
        except User.DoesNotExist:
            return ServiceResult(False, "Target user not found.", 404)

        if not target.requested_role:
            return ServiceResult(False, "No pending role request for this user.", 400)

        old_state = {
            "role": target.role,
            "requested_role": target.requested_role,
            "role_approved": target.role_approved,
        }

        if decision == "approve":
            if target.requested_role not in (User.ROLE_ZONE_LEAD, User.ROLE_ORGANIZER):
                return ServiceResult(False, "Requested role cannot be self-approved here.", 400)
            target.role = target.requested_role
            target.requested_role = ""
            target.role_approved = True
            action_name = "ROLE_APPROVED"
            msg = f"Approved {target.display_name} as {target.get_role_display()}."
        elif decision == "reject":
            target.role = User.ROLE_VOLUNTEER
            target.requested_role = ""
            target.role_approved = True
            action_name = "ROLE_REJECTED"
            msg = f"Declined elevated request for {target.display_name}; kept as Volunteer."
        else:
            return ServiceResult(False, "Invalid decision.", 400)

        target.save(update_fields=["role", "requested_role", "role_approved", "updated_at"])
        log_audit(
            action=action_name,
            actor=actor,
            entity_type="User",
            entity_id=target.username,
            old_state=old_state,
            new_state={
                "role": target.role,
                "requested_role": target.requested_role,
                "role_approved": target.role_approved,
            },
            result=AuditLog.RESULT_SUCCESS,
            reason=msg,
        )
        return ServiceResult(True, msg, 200)


def mark_attendance_record(
    *,
    actor: User,
    signup_id: int,
    new_status: str,
    remarks: str = "",
) -> ServiceResult:
    """Update attendance status for a confirmed signup."""
    if not actor.is_authenticated or not actor.can_manage_shifts:
        log_audit(
            action="ATTENDANCE_MARKED",
            actor=actor,
            entity_type="Signup",
            entity_id=str(signup_id),
            result=AuditLog.RESULT_REJECTED,
            reason="Unauthorized attendance update attempt",
        )
        return ServiceResult(False, "Permission denied.", 403)

    valid_statuses = {choice[0] for choice in Attendance.STATUS_CHOICES}
    if new_status not in valid_statuses:
        return ServiceResult(False, "Invalid attendance status.", 400)

    with transaction.atomic():
        try:
            signup = Signup.objects.select_related("shift", "shift__zone", "volunteer").get(pk=signup_id)
        except Signup.DoesNotExist:
            return ServiceResult(False, "Signup record not found.", 404)

        if actor.is_zone_lead and signup.shift.zone.lead_id != actor.id:
            log_audit(
                action="ATTENDANCE_MARKED",
                actor=actor,
                entity_type="Signup",
                entity_id=signup.code,
                result=AuditLog.RESULT_REJECTED,
                reason="Zone lead attempted attendance mark outside assigned zone",
            )
            return ServiceResult(False, "Zone Leads can only mark attendance in their assigned zone.", 403)

        attendance, _ = Attendance.objects.get_or_create(signup=signup)
        old_status = attendance.status
        attendance.status = new_status
        attendance.marked_by = actor
        attendance.remarks = remarks[:200]
        if new_status in (Attendance.STATUS_CHECKED_IN, Attendance.STATUS_COMPLETED) and not attendance.checked_in_at:
            attendance.checked_in_at = timezone.now()
        attendance.save()

        log_audit(
            action="ATTENDANCE_MARKED",
            actor=actor,
            entity_type="Attendance",
            entity_id=signup.code,
            old_state={"status": old_status},
            new_state={"status": new_status, "volunteer": signup.volunteer.volunteer_code},
            result=AuditLog.RESULT_SUCCESS,
            reason=f"Marked {signup.volunteer.volunteer_code} as {new_status}",
        )
        return ServiceResult(True, f"Updated attendance for {signup.volunteer.user.display_name}.", 200)
