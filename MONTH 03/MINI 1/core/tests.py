"""Comprehensive automated test suite for VolunteerConnect - Live Shift Planner."""

from datetime import timedelta
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Attendance, AuditLog, Event, Shift, Signup, User, Volunteer, Zone
from core.services import signup_for_shift, update_shift_capacity, withdraw_from_shift


class VolunteerConnectBaseMixin:
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user(
            username="admin_test",
            email="admin@test.local",
            password="StrongPass!123",
            full_name="Admin Tester",
            role=User.ROLE_ADMIN,
            role_approved=True,
        )
        self.organizer = User.objects.create_user(
            username="org_test",
            email="org@test.local",
            password="StrongPass!123",
            full_name="Organizer Tester",
            role=User.ROLE_ORGANIZER,
            role_approved=True,
        )
        self.zone_lead = User.objects.create_user(
            username="lead_test",
            email="lead@test.local",
            password="StrongPass!123",
            full_name="Zone Lead Tester",
            role=User.ROLE_ZONE_LEAD,
            role_approved=True,
        )
        self.pending_lead = User.objects.create_user(
            username="pending_lead",
            email="pending@test.local",
            password="StrongPass!123",
            full_name="Pending Lead",
            role=User.ROLE_VOLUNTEER,
            requested_role=User.ROLE_ZONE_LEAD,
            role_approved=False,
        )
        self.vol1 = User.objects.create_user(
            username="vol_one",
            email="vol1@test.local",
            password="StrongPass!123",
            full_name="Volunteer One",
            role=User.ROLE_VOLUNTEER,
            role_approved=True,
        )
        self.vol2 = User.objects.create_user(
            username="vol_two",
            email="vol2@test.local",
            password="StrongPass!123",
            full_name="Volunteer Two",
            role=User.ROLE_VOLUNTEER,
            role_approved=True,
        )
        for u in (self.admin, self.organizer, self.zone_lead, self.pending_lead, self.vol1, self.vol2):
            Volunteer.objects.create(user=u)

        self.zone1 = Zone.objects.create(name="North Zone", location_area="Gate A", lead=self.zone_lead)
        self.zone2 = Zone.objects.create(name="South Zone", location_area="Gate B", lead=self.organizer)
        now = timezone.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
        self.event = Event.objects.create(
            title="City Fest",
            event_date=now.date(),
            organizer=self.organizer,
            status=Event.STATUS_ACTIVE,
        )
        self.shift_one_seat = Shift.objects.create(
            event=self.event,
            zone=self.zone1,
            title="Check-In Desk",
            start_time=now.replace(hour=9),
            end_time=now.replace(hour=12),
            capacity=1,
            created_by=self.organizer,
        )
        self.shift_overlapping = Shift.objects.create(
            event=self.event,
            zone=self.zone2,
            title="Stage Mic Runner",
            start_time=now.replace(hour=10),
            end_time=now.replace(hour=13),
            capacity=3,
            created_by=self.organizer,
        )
        self.shift_non_overlapping = Shift.objects.create(
            event=self.event,
            zone=self.zone2,
            title="Afternoon Cleanup",
            start_time=now.replace(hour=14),
            end_time=now.replace(hour=17),
            capacity=3,
            created_by=self.organizer,
        )


class ShiftRulesAndConcurrencyTests(VolunteerConnectBaseMixin, TestCase):
    def test_01_last_seat_signup_blocks_excess_capacity(self):
        r1 = signup_for_shift(user=self.vol1, shift_id=self.shift_one_seat.id)
        r2 = signup_for_shift(user=self.vol2, shift_id=self.shift_one_seat.id)
        self.assertTrue(r1.ok)
        self.assertFalse(r2.ok)
        self.assertEqual(r2.status_code, 409)
        self.shift_one_seat.refresh_from_db()
        self.assertEqual(self.shift_one_seat.confirmed_count, 1)
        self.assertEqual(self.shift_one_seat.status, Shift.STATUS_FULL)

    def test_02_overlapping_shift_is_rejected_and_audited(self):
        r1 = signup_for_shift(user=self.vol1, shift_id=self.shift_one_seat.id)
        r2 = signup_for_shift(user=self.vol1, shift_id=self.shift_overlapping.id)
        self.assertTrue(r1.ok)
        self.assertFalse(r2.ok)
        self.assertIn("overlap", r2.message.lower())
        conflict_log = AuditLog.objects.filter(
            action="SHIFT_SIGNUP", result=AuditLog.RESULT_CONFLICT, actor=self.vol1
        ).first()
        self.assertIsNotNone(conflict_log)

    def test_03_non_overlapping_shift_succeeds(self):
        r1 = signup_for_shift(user=self.vol1, shift_id=self.shift_one_seat.id)
        r2 = signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id)
        self.assertTrue(r1.ok)
        self.assertTrue(r2.ok)
        self.assertEqual(Signup.objects.filter(volunteer=self.vol1.volunteer_profile, status=Signup.STATUS_CONFIRMED).count(), 2)

    def test_04_duplicate_signup_blocked(self):
        signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id)
        dup = signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id)
        self.assertFalse(dup.ok)
        self.assertEqual(dup.status_code, 409)

    def test_05_idempotency_key_deduplicates_retry(self):
        r1 = signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id, idempotency_key="idem-abc-1")
        r2 = signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id, idempotency_key="idem-abc-1")
        self.assertTrue(r1.ok)
        self.assertTrue(r2.ok)
        self.assertTrue(r2.data.get("idempotent_replay"))
        self.assertEqual(Signup.objects.filter(shift=self.shift_non_overlapping, status=Signup.STATUS_CONFIRMED).count(), 1)

    def test_06_withdraw_reopens_full_shift(self):
        signup_for_shift(user=self.vol1, shift_id=self.shift_one_seat.id)
        self.shift_one_seat.refresh_from_db()
        self.assertEqual(self.shift_one_seat.status, Shift.STATUS_FULL)

        w = withdraw_from_shift(user=self.vol1, shift_id=self.shift_one_seat.id)
        self.assertTrue(w.ok)
        self.shift_one_seat.refresh_from_db()
        self.assertEqual(self.shift_one_seat.status, Shift.STATUS_OPEN)
        self.assertEqual(self.shift_one_seat.vacancies, 1)

    def test_07_reduce_capacity_mid_session_preserves_audit_history(self):
        signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id)
        self.shift_non_overlapping.refresh_from_db()
        res = update_shift_capacity(
            actor=self.organizer,
            shift_id=self.shift_non_overlapping.id,
            new_capacity=1,
            expected_version=self.shift_non_overlapping.version,
        )
        self.assertTrue(res.ok)
        self.shift_non_overlapping.refresh_from_db()
        self.assertEqual(self.shift_non_overlapping.status, Shift.STATUS_FULL)

        # Second volunteer now blocked by reduced capacity
        r2 = signup_for_shift(user=self.vol2, shift_id=self.shift_non_overlapping.id)
        self.assertFalse(r2.ok)

        # Audit log preserved with old_state and new_state
        cap_audit = AuditLog.objects.filter(action="CAPACITY_UPDATED", entity_id=self.shift_non_overlapping.code).first()
        self.assertIsNotNone(cap_audit)
        self.assertEqual(cap_audit.old_state["capacity"], 3)
        self.assertEqual(cap_audit.new_state["capacity"], 1)

    def test_08_reduce_capacity_below_confirmed_is_safely_rejected(self):
        signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id)
        signup_for_shift(user=self.vol2, shift_id=self.shift_non_overlapping.id)
        res = update_shift_capacity(actor=self.organizer, shift_id=self.shift_non_overlapping.id, new_capacity=1)
        self.assertFalse(res.ok)
        self.assertEqual(res.status_code, 409)
        self.shift_non_overlapping.refresh_from_db()
        self.assertEqual(self.shift_non_overlapping.capacity, 3)

    def test_09_optimistic_version_conflict_rejected(self):
        res = update_shift_capacity(
            actor=self.organizer,
            shift_id=self.shift_non_overlapping.id,
            new_capacity=5,
            expected_version=999,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.status_code, 409)


class AuthorizationAndViewsTests(VolunteerConnectBaseMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()

    def test_10_signup_page_registers_and_hashes_password(self):
        res = self.client.post(
            reverse("signup"),
            {
                "full_name": "Kiran Patel",
                "username": "kiran_patel",
                "email": "kiran@community.org",
                "requested_role": User.ROLE_ZONE_LEAD,
                "skills": "Logistics",
                "availability_note": "Weekends",
                "password": "SafePassword!2026",
                "confirm_password": "SafePassword!2026",
            },
        )
        self.assertEqual(res.status_code, 302)
        user = User.objects.get(username="kiran_patel")
        self.assertNotEqual(user.password, "SafePassword!2026")
        self.assertEqual(user.role, User.ROLE_VOLUNTEER)
        self.assertEqual(user.requested_role, User.ROLE_ZONE_LEAD)
        self.assertFalse(user.role_approved)
        self.assertTrue(hasattr(user, "volunteer_profile"))

    def test_11_unapproved_role_cannot_create_shift_or_approve_roles(self):
        self.client.force_login(self.pending_lead)
        r_create = self.client.get(reverse("shift_create"))
        r_coord = self.client.get(reverse("coordinator_panel"))
        self.assertEqual(r_create.status_code, 403)
        self.assertEqual(r_coord.status_code, 403)

    def test_12_volunteer_cannot_update_capacity_or_mark_attendance(self):
        signup_for_shift(user=self.vol1, shift_id=self.shift_non_overlapping.id)
        sg = Signup.objects.get(shift=self.shift_non_overlapping, volunteer=self.vol1.volunteer_profile)

        self.client.force_login(self.vol2)
        r_cap = self.client.post(reverse("shift_capacity", args=[self.shift_non_overlapping.id]), {"capacity": 10})
        r_att = self.client.post(reverse("attendance_mark", args=[sg.id]), {"status": Attendance.STATUS_CHECKED_IN})
        self.assertEqual(r_cap.status_code, 302)  # redirects back with error message, capacity unchanged
        self.shift_non_overlapping.refresh_from_db()
        self.assertEqual(self.shift_non_overlapping.capacity, 3)
        sg.attendance.refresh_from_db()
        self.assertEqual(sg.attendance.status, Attendance.STATUS_PENDING)

    def test_13_zone_lead_blocked_outside_assigned_zone(self):
        self.client.force_login(self.zone_lead)
        # shift_non_overlapping belongs to zone2 (led by organizer, not zone_lead)
        r_edit = self.client.get(reverse("shift_edit", args=[self.shift_non_overlapping.id]))
        self.assertEqual(r_edit.status_code, 403)

    def test_14_organizer_approves_pending_role_request(self):
        self.client.force_login(self.organizer)
        res = self.client.post(
            reverse("role_decision", args=[self.pending_lead.id]),
            {"decision": "approve"},
        )
        self.assertEqual(res.status_code, 302)
        self.pending_lead.refresh_from_db()
        self.assertEqual(self.pending_lead.role, User.ROLE_ZONE_LEAD)
        self.assertTrue(self.pending_lead.role_approved)
        self.assertTrue(AuditLog.objects.filter(action="ROLE_APPROVED", entity_id=self.pending_lead.username).exists())

    def test_15_live_state_api_and_server_filters(self):
        self.client.force_login(self.vol1)
        res = self.client.get(reverse("live_state_api"), {"q": "Cleanup"})
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertIn("server_time", payload)
        self.assertEqual(len(payload["shifts"]), 1)
        self.assertEqual(payload["shifts"][0]["title"], "Afternoon Cleanup")

    def test_16_shift_signup_endpoint_ajax_json(self):
        self.client.force_login(self.vol1)
        res = self.client.post(
            reverse("shift_signup", args=[self.shift_non_overlapping.id]),
            {"idempotency_key": "ajax-key-1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(res.status_code, 201)
        self.assertTrue(res.json()["ok"])

    def test_17_all_pages_render_without_template_errors(self):
        for name in ("landing", "signup", "login"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 200, f"Failed rendering {name}")

        self.client.force_login(self.organizer)
        for url in (
            reverse("dashboard"),
            reverse("shift_detail", args=[self.shift_one_seat.id]),
            reverse("shift_create"),
            reverse("coordinator_panel"),
            reverse("audit_logs"),
            reverse("profile"),
        ):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, f"Failed rendering {url}")

