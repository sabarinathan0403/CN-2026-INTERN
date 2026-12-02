from django.urls import path
from core import views

urlpatterns = [
    path("", views.landing_view, name="landing"),
    path("accounts/signup/", views.signup_view, name="signup"),
    path("accounts/login/", views.login_view, name="login"),
    path("accounts/logout/", views.logout_view, name="logout"),
    path("dashboard/", views.dashboard_view, name="dashboard"),
    path("shifts/create/", views.shift_create_view, name="shift_create"),
    path("shifts/<int:shift_id>/", views.shift_detail_view, name="shift_detail"),
    path("shifts/<int:shift_id>/edit/", views.shift_edit_view, name="shift_edit"),
    path("shifts/<int:shift_id>/signup/", views.shift_signup_action, name="shift_signup"),
    path("shifts/<int:shift_id>/withdraw/", views.shift_withdraw_action, name="shift_withdraw"),
    path("shifts/<int:shift_id>/capacity/", views.shift_capacity_action, name="shift_capacity"),
    path("attendance/<int:signup_id>/mark/", views.attendance_mark_action, name="attendance_mark"),
    path("coordinator/", views.coordinator_panel_view, name="coordinator_panel"),
    path("coordinator/roles/<int:user_id>/decide/", views.role_decision_action, name="role_decision"),
    path("audit/", views.audit_logs_view, name="audit_logs"),
    path("profile/", views.profile_view, name="profile"),
    path("api/live-state/", views.live_state_api, name="live_state_api"),
]
