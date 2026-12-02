"""Validated Django forms for registration, shifts, events, zones, and notices."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password

from core.models import Announcement, Event, Shift, User, Zone


class SignupForm(forms.Form):
    """Role-aware self-registration form with strict privacy and input rules."""

    full_name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "e.g., Aarav Sharma", "class": "vc-input"}),
    )
    username = forms.SlugField(
        max_length=60,
        widget=forms.TextInput(attrs={"placeholder": "e.g., aarav.sharma", "class": "vc-input"}),
        help_text="Letters, numbers, underscores or hyphens only.",
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"placeholder": "aarav@community.org", "class": "vc-input"}),
    )
    requested_role = forms.ChoiceField(
        choices=User.SIGNUP_ROLE_CHOICES,
        initial=User.ROLE_VOLUNTEER,
        widget=forms.Select(attrs={"class": "vc-input"}),
        help_text="Volunteers gain instant shift access. Lead/Organizer roles require coordinator approval.",
    )
    skills = forms.CharField(
        max_length=250,
        required=False,
        widget=forms.TextInput(
            attrs={"placeholder": "e.g., First Aid, Registration Desk, Stage Tech", "class": "vc-input"}
        ),
    )
    availability_note = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={"placeholder": "e.g., Morning & Afternoon Shifts", "class": "vc-input"}
        ),
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"placeholder": "Create a strong password", "class": "vc-input"}),
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={"placeholder": "Re-enter password", "class": "vc-input"}),
    )

    def clean_username(self):
        username = self.cleaned_data["username"].strip().lower()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken. Please pick another.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned = super().clean()
        pwd = cleaned.get("password")
        confirm = cleaned.get("confirm_password")
        if pwd and confirm and pwd != confirm:
            self.add_error("confirm_password", "Passwords do not match.")
        if pwd:
            validate_password(pwd)
        return cleaned


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        widget=forms.TextInput(attrs={"placeholder": "Enter username", "class": "vc-input"})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"placeholder": "Enter password", "class": "vc-input"})
    )


class ShiftForm(forms.ModelForm):
    class Meta:
        model = Shift
        fields = [
            "event",
            "zone",
            "title",
            "role_required",
            "start_time",
            "end_time",
            "capacity",
            "status",
        ]
        widgets = {
            "event": forms.Select(attrs={"class": "vc-input"}),
            "zone": forms.Select(attrs={"class": "vc-input"}),
            "title": forms.TextInput(attrs={"placeholder": "e.g., Main Gate Welcome Desk", "class": "vc-input"}),
            "role_required": forms.TextInput(attrs={"placeholder": "e.g., Check-In Greeter", "class": "vc-input"}),
            "start_time": forms.DateTimeInput(
                attrs={"type": "datetime-local", "class": "vc-input"}, format="%Y-%m-%dT%H:%M"
            ),
            "end_time": forms.DateTimeInput(
                attrs={"type": "datetime-local", "class": "vc-input"}, format="%Y-%m-%dT%H:%M"
            ),
            "capacity": forms.NumberInput(attrs={"min": "1", "max": "500", "class": "vc-input"}),
            "status": forms.Select(attrs={"class": "vc-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["start_time"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"]
        self.fields["end_time"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"]


class EventForm(forms.ModelForm):
    class Meta:
        model = Event
        fields = ["title", "description", "event_date", "status"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "e.g., Green City Cleanup Drive", "class": "vc-input"}),
            "description": forms.Textarea(
                attrs={"rows": 3, "placeholder": "Brief operational overview...", "class": "vc-input"}
            ),
            "event_date": forms.DateInput(attrs={"type": "date", "class": "vc-input"}),
            "status": forms.Select(attrs={"class": "vc-input"}),
        }


class ZoneForm(forms.ModelForm):
    class Meta:
        model = Zone
        fields = ["name", "location_area", "color", "lead"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g., North Pavilion", "class": "vc-input"}),
            "location_area": forms.TextInput(attrs={"placeholder": "e.g., Gate 1 & Plaza", "class": "vc-input"}),
            "color": forms.TextInput(attrs={"type": "color", "class": "vc-input h-10"}),
            "lead": forms.Select(attrs={"class": "vc-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lead"].queryset = User.objects.filter(
            role__in=[User.ROLE_ZONE_LEAD, User.ROLE_ORGANIZER, User.ROLE_ADMIN],
            role_approved=True,
        )


class AnnouncementForm(forms.ModelForm):
    class Meta:
        model = Announcement
        fields = ["title", "message", "priority", "event", "zone"]
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": "e.g., Gate B Shift Briefing Moved", "class": "vc-input"}),
            "message": forms.Textarea(
                attrs={"rows": 3, "placeholder": "Share live updates with volunteers...", "class": "vc-input"}
            ),
            "priority": forms.Select(attrs={"class": "vc-input"}),
            "event": forms.Select(attrs={"class": "vc-input"}),
            "zone": forms.Select(attrs={"class": "vc-input"}),
        }
