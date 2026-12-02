"""Normalized persistent database models for VolunteerConnect - Live Shift Planner."""

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


def _generate_next_code(model_cls, prefix: str, pad: int = 4) -> str:
    """Generate predictable human-readable codes like VOL-0001 or SHF-1001."""
    last = model_cls.objects.order_by("-id").values_list("id", flat=True).first() or 0
    return f"{prefix}-{last + 1:0{pad}d}"


class User(AbstractUser):
    """Multi-role user account with explicit approval state for elevated roles."""

    ROLE_VOLUNTEER = "VOLUNTEER"
    ROLE_ZONE_LEAD = "ZONE_LEAD"
    ROLE_ORGANIZER = "ORGANIZER"
    ROLE_ADMIN = "ADMIN"

    ROLE_CHOICES = [
        (ROLE_VOLUNTEER, "Volunteer"),
        (ROLE_ZONE_LEAD, "Zone Lead"),
        (ROLE_ORGANIZER, "Organizer"),
        (ROLE_ADMIN, "Administrator"),
    ]

    SIGNUP_ROLE_CHOICES = [
        (ROLE_VOLUNTEER, "Volunteer (Instant Access)"),
        (ROLE_ZONE_LEAD, "Zone Lead (Requires Coordinator Approval)"),
        (ROLE_ORGANIZER, "Organizer (Requires Admin Approval)"),
    ]

    full_name = models.CharField(max_length=120, blank=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_VOLUNTEER)
    requested_role = models.CharField(max_length=20, choices=ROLE_CHOICES, blank=True, default="")
    role_approved = models.BooleanField(default=True)
    avatar_color = models.CharField(max_length=20, default="#0ea5e9")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def display_name(self) -> str:
        return self.full_name.strip() or self.get_full_name().strip() or self.username

    @property
    def initials(self) -> str:
        parts = self.display_name.split()
        if len(parts) >= 2:
            return (parts[0][0] + parts[1][0]).upper()
        return self.display_name[:2].upper()

    @property
    def is_admin_role(self) -> bool:
        return (self.role == self.ROLE_ADMIN and self.role_approved) or self.is_superuser

    @property
    def is_organizer(self) -> bool:
        return self.role in (self.ROLE_ORGANIZER, self.ROLE_ADMIN) and self.role_approved

    @property
    def is_zone_lead(self) -> bool:
        return self.role == self.ROLE_ZONE_LEAD and self.role_approved

    @property
    def can_manage_shifts(self) -> bool:
        return (
            self.role in (self.ROLE_ZONE_LEAD, self.ROLE_ORGANIZER, self.ROLE_ADMIN)
            and self.role_approved
        ) or self.is_superuser

    @property
    def can_approve_roles(self) -> bool:
        return (self.role in (self.ROLE_ORGANIZER, self.ROLE_ADMIN) and self.role_approved) or self.is_superuser

    @property
    def has_pending_role_request(self) -> bool:
        return bool(self.requested_role and self.requested_role != self.role and not self.role_approved)

    def __str__(self) -> str:
        return f"{self.display_name} ({self.get_role_display()})"


class Volunteer(models.Model):
    """Volunteer profile linked 1:1 with a user account (minimal synthetic/operational data only)."""

    TIER_STARTER = "STARTER"
    TIER_RELIABLE = "RELIABLE"
    TIER_LEAD_STAR = "LEAD_STAR"

    TIER_CHOICES = [
        (TIER_STARTER, "Community Starter"),
        (TIER_RELIABLE, "Verified Responder"),
        (TIER_LEAD_STAR, "Core Shift Champion"),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="volunteer_profile")
    volunteer_code = models.CharField(max_length=24, unique=True, blank=True)
    skills = models.CharField(max_length=250, blank=True, default="Crowd Guidance, Registration Desk")
    availability_note = models.CharField(max_length=200, blank=True, default="Weekends & Event Days")
    badge_tier = models.CharField(max_length=20, choices=TIER_CHOICES, default=TIER_STARTER)
    is_active_roster = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.volunteer_code:
            self.volunteer_code = _generate_next_code(Volunteer, "VOL", 4)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.volunteer_code} - {self.user.display_name}"


class Zone(models.Model):
    """Operational venue zone overseen by a Zone Lead."""

    code = models.CharField(max_length=20, unique=True, blank=True)
    name = models.CharField(max_length=100)
    location_area = models.CharField(max_length=150)
    color = models.CharField(max_length=20, default="#10b981")
    lead = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="managed_zones",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code"]

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _generate_next_code(Zone, "ZN", 2)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.code} • {self.name}"


class Event(models.Model):
    """Community event that groups multiple shifts across zones."""

    STATUS_DRAFT = "DRAFT"
    STATUS_ACTIVE = "ACTIVE"
    STATUS_COMPLETED = "COMPLETED"
    STATUS_CANCELLED = "CANCELLED"

    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    code = models.CharField(max_length=20, unique=True, blank=True)
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    event_date = models.DateField()
    organizer = models.ForeignKey(User, on_delete=models.PROTECT, related_name="organized_events")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["event_date", "code"]

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _generate_next_code(Event, "EVT", 3)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.code} - {self.title}"


class Shift(models.Model):
    """Time-bounded volunteer shift with strict capacity and optimistic version tracking."""

    STATUS_OPEN = "OPEN"
    STATUS_FULL = "FULL"
    STATUS_CLOSED = "CLOSED"
    STATUS_CANCELLED = "CANCELLED"

    STATUS_CHOICES = [
        (STATUS_OPEN, "Open"),
        (STATUS_FULL, "Full"),
        (STATUS_CLOSED, "Closed"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    code = models.CharField(max_length=24, unique=True, blank=True)
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="shifts")
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, related_name="shifts")
    title = models.CharField(max_length=160)
    role_required = models.CharField(max_length=80, default="General Volunteer")
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    capacity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="created_shifts")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_time", "code"]

    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError("Shift end time must be strictly after start time.")

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _generate_next_code(Shift, "SHF", 4)
        super().save(*args, **kwargs)

    @property
    def confirmed_count(self) -> int:
        return self.signups.filter(status=Signup.STATUS_CONFIRMED).count()

    @property
    def vacancies(self) -> int:
        return max(0, self.capacity - self.confirmed_count)

    @property
    def fill_percentage(self) -> int:
        if self.capacity <= 0:
            return 100
        return min(100, int((self.confirmed_count / self.capacity) * 100))

    def sync_status_from_occupancy(self):
        """Update OPEN/FULL automatically unless manually CLOSED or CANCELLED."""
        if self.status in (self.STATUS_CLOSED, self.STATUS_CANCELLED):
            return
        self.status = self.STATUS_FULL if self.confirmed_count >= self.capacity else self.STATUS_OPEN

    def __str__(self) -> str:
        return f"{self.code} - {self.title}"


class Signup(models.Model):
    """Volunteer assignment to a shift, protected by partial unique constraint."""

    STATUS_CONFIRMED = "CONFIRMED"
    STATUS_CANCELLED = "CANCELLED"
    STATUS_REJECTED = "REJECTED"

    STATUS_CHOICES = [
        (STATUS_CONFIRMED, "Confirmed"),
        (STATUS_CANCELLED, "Withdrawn"),
        (STATUS_REJECTED, "Rejected"),
    ]

    code = models.CharField(max_length=24, unique=True, blank=True)
    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="signups")
    volunteer = models.ForeignKey(Volunteer, on_delete=models.CASCADE, related_name="signups")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_CONFIRMED)
    idempotency_key = models.CharField(max_length=64, null=True, blank=True, unique=True)
    notes = models.CharField(max_length=250, blank=True)
    signed_up_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-signed_up_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["shift", "volunteer"],
                condition=Q(status="CONFIRMED"),
                name="uniq_active_shift_volunteer_signup",
            )
        ]

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _generate_next_code(Signup, "SGN", 4)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.code}: {self.volunteer.volunteer_code} -> {self.shift.code} ({self.status})"


class Attendance(models.Model):
    """Check-in & completion tracking for confirmed signups."""

    STATUS_PENDING = "PENDING"
    STATUS_CHECKED_IN = "CHECKED_IN"
    STATUS_COMPLETED = "COMPLETED"
    STATUS_NO_SHOW = "NO_SHOW"

    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending Check-In"),
        (STATUS_CHECKED_IN, "Checked In"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_NO_SHOW, "No-Show"),
    ]

    signup = models.OneToOneField(Signup, on_delete=models.CASCADE, related_name="attendance")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    checked_in_at = models.DateTimeField(null=True, blank=True)
    marked_by = models.ForeignKey(
        User,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="marked_attendances",
    )
    remarks = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.signup.code} - {self.get_status_display()}"


class Announcement(models.Model):
    """Live schedule notices and coordinator alerts."""

    PRIORITY_INFO = "INFO"
    PRIORITY_URGENT = "URGENT"
    PRIORITY_SCHEDULE = "SCHEDULE_CHANGE"

    PRIORITY_CHOICES = [
        (PRIORITY_INFO, "Information"),
        (PRIORITY_URGENT, "Urgent Alert"),
        (PRIORITY_SCHEDULE, "Schedule Change"),
    ]

    code = models.CharField(max_length=24, unique=True, blank=True)
    title = models.CharField(max_length=160)
    message = models.TextField()
    priority = models.CharField(max_length=24, choices=PRIORITY_CHOICES, default=PRIORITY_INFO)
    event = models.ForeignKey(Event, null=True, blank=True, on_delete=models.CASCADE, related_name="announcements")
    zone = models.ForeignKey(Zone, null=True, blank=True, on_delete=models.CASCADE, related_name="announcements")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="announcements")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = _generate_next_code(Announcement, "ANN", 4)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.code} - {self.title}"


class AuditLog(models.Model):
    """Immutable audit log capturing actor, action, timestamp, old/new state, and result."""

    RESULT_SUCCESS = "SUCCESS"
    RESULT_REJECTED = "REJECTED"
    RESULT_CONFLICT = "CONFLICT"

    RESULT_CHOICES = [
        (RESULT_SUCCESS, "Success"),
        (RESULT_REJECTED, "Rejected"),
        (RESULT_CONFLICT, "Conflict"),
    ]

    action = models.CharField(max_length=80)
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_logs")
    actor_username = models.CharField(max_length=150)
    entity_type = models.CharField(max_length=60)
    entity_id = models.CharField(max_length=60)
    old_state = models.JSONField(default=dict, blank=True)
    new_state = models.JSONField(default=dict, blank=True)
    result = models.CharField(max_length=20, choices=RESULT_CHOICES, default=RESULT_SUCCESS)
    reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"[{self.result}] {self.action} by {self.actor_username} on {self.entity_type}:{self.entity_id}"
