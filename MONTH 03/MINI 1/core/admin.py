from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from core.models import Announcement, Attendance, AuditLog, Event, Shift, Signup, User, Volunteer, Zone


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "full_name", "role", "requested_role", "role_approved", "is_active")
    list_filter = ("role", "role_approved", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("VolunteerConnect Role", {"fields": ("full_name", "role", "requested_role", "role_approved", "avatar_color")}),
    )


admin.site.register(Volunteer)
admin.site.register(Zone)
admin.site.register(Event)
admin.site.register(Shift)
admin.site.register(Signup)
admin.site.register(Attendance)
admin.site.register(Announcement)
admin.site.register(AuditLog)
