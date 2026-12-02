"""Idempotent management command to seed synthetic demo data for VolunteerConnect."""

from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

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


class Command(BaseCommand):
    help = "Seed synthetic demo users, zones, events, shifts, signups, and audit logs."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Clear existing domain records before seeding.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            AuditLog.objects.all().delete()
            Announcement.objects.all().delete()
            Attendance.objects.all().delete()
            Signup.objects.all().delete()
            Shift.objects.all().delete()
            Event.objects.all().delete()
            Zone.objects.all().delete()
            Volunteer.objects.all().delete()
            User.objects.filter(is_superuser=False).delete()
            self.stdout.write(self.style.WARNING("Cleared existing data."))

        if Shift.objects.exists():
            self.stdout.write(self.style.SUCCESS("Seed data already present (skipping; use --reset to rebuild)."))
            return

        # 1. Synthetic Demo Accounts (only created for local/demo evaluation)
        admin_user = User.objects.create_user(
            username="admin_maya",
            email="maya.admin@volunteerconnect.demo",
            password="DemoPass!2026",
            full_name="Maya Krishnan",
            role=User.ROLE_ADMIN,
            role_approved=True,
            is_staff=True,
            is_superuser=True,
            avatar_color="#6366f1",
        )
        organizer = User.objects.create_user(
            username="org_arjun",
            email="arjun.org@volunteerconnect.demo",
            password="DemoPass!2026",
            full_name="Arjun Mehta",
            role=User.ROLE_ORGANIZER,
            role_approved=True,
            avatar_color="#0ea5e9",
        )
        lead_north = User.objects.create_user(
            username="lead_priya",
            email="priya.lead@volunteerconnect.demo",
            password="DemoPass!2026",
            full_name="Priya Nair",
            role=User.ROLE_ZONE_LEAD,
            role_approved=True,
            avatar_color="#10b981",
        )
        lead_stage = User.objects.create_user(
            username="lead_kabir",
            email="kabir.lead@volunteerconnect.demo",
            password="DemoPass!2026",
            full_name="Kabir Rao",
            role=User.ROLE_ZONE_LEAD,
            role_approved=True,
            avatar_color="#f59e0b",
        )
        vol_ananya = User.objects.create_user(
            username="vol_ananya",
            email="ananya.vol@volunteerconnect.demo",
            password="DemoPass!2026",
            full_name="Ananya Iyer",
            role=User.ROLE_VOLUNTEER,
            role_approved=True,
            avatar_color="#14b8a6",
        )
        vol_rohan = User.objects.create_user(
            username="vol_rohan",
            email="rohan.vol@volunteerconnect.demo",
            password="DemoPass!2026",
            full_name="Rohan Verma",
            role=User.ROLE_VOLUNTEER,
            role_approved=True,
            avatar_color="#ec4899",
        )
        vol_pending = User.objects.create_user(
            username="vol_sneha",
            email="sneha.pending@volunteerconnect.demo",
            password="DemoPass!2026",
            full_name="Sneha Kulkarni",
            role=User.ROLE_VOLUNTEER,
            requested_role=User.ROLE_ZONE_LEAD,
            role_approved=False,
            avatar_color="#8b5cf6",
        )

        Volunteer.objects.create(
            user=admin_user, skills="Platform Governance, Escalation", badge_tier=Volunteer.TIER_LEAD_STAR
        )
        Volunteer.objects.create(
            user=organizer, skills="Roster Strategy, Capacity Planning", badge_tier=Volunteer.TIER_LEAD_STAR
        )
        Volunteer.objects.create(
            user=lead_north, skills="Gate Logistics, Crowd Flow", badge_tier=Volunteer.TIER_RELIABLE
        )
        Volunteer.objects.create(
            user=lead_stage, skills="AV Coordination, Stage Safety", badge_tier=Volunteer.TIER_RELIABLE
        )
        v_ananya = Volunteer.objects.create(
            user=vol_ananya,
            skills="First Aid, Guest Check-In, Bilingual Helpdesk",
            availability_note="Morning & Afternoon",
            badge_tier=Volunteer.TIER_RELIABLE,
        )
        v_rohan = Volunteer.objects.create(
            user=vol_rohan,
            skills="Equipment Setup, Sustainability Sorting",
            availability_note="Full Event Day",
            badge_tier=Volunteer.TIER_STARTER,
        )
        v_sneha = Volunteer.objects.create(
            user=vol_pending,
            skills="Zone Briefing, Medical Runner",
            availability_note="Weekends",
            badge_tier=Volunteer.TIER_STARTER,
        )

        # 2. Zones
        z_north = Zone.objects.create(
            code="ZN-01",
            name="North Gate Pavilion",
            location_area="Entrance Plaza & Check-In Kiosks",
            color="#0ea5e9",
            lead=lead_north,
        )
        z_stage = Zone.objects.create(
            code="ZN-02",
            name="Main Amphitheater",
            location_area="Central Stage & Seating Bowl",
            color="#6366f1",
            lead=lead_stage,
        )
        z_eco = Zone.objects.create(
            code="ZN-03",
            name="Eco & Hydration Hub",
            location_area="East Lawn Water & Zero-Waste Station",
            color="#10b981",
            lead=lead_north,
        )
        z_care = Zone.objects.create(
            code="ZN-04",
            name="First-Aid & Accessibility",
            location_area="South Courtyard Care Tent",
            color="#f59e0b",
            lead=lead_stage,
        )

        # 3. Events
        base_day = timezone.localtime(timezone.now()).replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
        e_summit = Event.objects.create(
            code="EVT-101",
            title="Civic Innovation & Green Fest 2026",
            description="Annual community sustainability showcase, workshops, and youth innovation booths.",
            event_date=base_day.date(),
            organizer=organizer,
            status=Event.STATUS_ACTIVE,
        )
        e_run = Event.objects.create(
            code="EVT-102",
            title="Sunrise Community 5K & Wellness Camp",
            description="Neighborhood morning fun run with hydration points and accessibility escorts.",
            event_date=(base_day + timedelta(days=2)).date(),
            organizer=organizer,
            status=Event.STATUS_ACTIVE,
        )

        # 4. Shifts (designed with clear times including overlapping slots to test clash protection!)
        d1_08 = base_day.replace(hour=8)
        d1_11 = base_day.replace(hour=11)
        d1_12 = base_day.replace(hour=12)
        d1_15 = base_day.replace(hour=15)
        d1_18 = base_day.replace(hour=18)

        d2_06 = (base_day + timedelta(days=2)).replace(hour=6)
        d2_09 = (base_day + timedelta(days=2)).replace(hour=9)
        d2_10 = (base_day + timedelta(days=2)).replace(hour=10)
        d2_13 = (base_day + timedelta(days=2)).replace(hour=13)

        s1 = Shift.objects.create(
            code="SHF-1001",
            event=e_summit,
            zone=z_north,
            title="Morning Welcome & Badge Check-In",
            role_required="Registration Greeter",
            start_time=d1_08,
            end_time=d1_11,
            capacity=4,
            status=Shift.STATUS_OPEN,
            created_by=organizer,
        )
        s2 = Shift.objects.create(
            code="SHF-1002",
            event=e_summit,
            zone=z_stage,
            title="Keynote Stage Usher & Mic Runner",
            role_required="Stage Coordinator",
            start_time=d1_08 + timedelta(hours=1),  # 09:00-12:00 overlaps SHF-1001!
            end_time=d1_12,
            capacity=3,
            status=Shift.STATUS_OPEN,
            created_by=organizer,
        )
        s3 = Shift.objects.create(
            code="SHF-1003",
            event=e_summit,
            zone=z_eco,
            title="Zero-Waste Sorting & Refill Bar",
            role_required="Eco Steward",
            start_time=d1_12,
            end_time=d1_15,
            capacity=2,  # Small capacity: great for last-seat concurrency demo!
            status=Shift.STATUS_OPEN,
            created_by=organizer,
        )
        s4 = Shift.objects.create(
            code="SHF-1004",
            event=e_summit,
            zone=z_care,
            title="Afternoon Accessibility & Care Desk",
            role_required="Care Support",
            start_time=d1_15,
            end_time=d1_18,
            capacity=3,
            status=Shift.STATUS_OPEN,
            created_by=organizer,
        )
        s5 = Shift.objects.create(
            code="SHF-1005",
            event=e_run,
            zone=z_eco,
            title="5K Hydration Point Mile-2 Crew",
            role_required="Hydration Lead",
            start_time=d2_06,
            end_time=d2_09,
            capacity=5,
            status=Shift.STATUS_OPEN,
            created_by=organizer,
        )
        s6 = Shift.objects.create(
            code="SHF-1006",
            event=e_run,
            zone=z_north,
            title="Finisher Medal & Recovery Zone",
            role_required="Finisher Marshal",
            start_time=d2_10,
            end_time=d2_13,
            capacity=1,  # 1-seat shift for instant full state transition demo
            status=Shift.STATUS_OPEN,
            created_by=organizer,
        )

        # 5. Initial Signups + Attendance
        sg1 = Signup.objects.create(shift=s1, volunteer=v_ananya, status=Signup.STATUS_CONFIRMED)
        Attendance.objects.create(signup=sg1, status=Attendance.STATUS_CHECKED_IN, marked_by=lead_north)

        sg2 = Signup.objects.create(shift=s3, volunteer=v_rohan, status=Signup.STATUS_CONFIRMED)
        Attendance.objects.create(signup=sg2, status=Attendance.STATUS_PENDING)

        sg3 = Signup.objects.create(shift=s4, volunteer=v_sneha, status=Signup.STATUS_CONFIRMED)
        Attendance.objects.create(signup=sg3, status=Attendance.STATUS_PENDING)

        for sh in (s1, s2, s3, s4, s5, s6):
            sh.sync_status_from_occupancy()
            sh.save()

        # 6. Live Announcements
        Announcement.objects.create(
            code="ANN-0001",
            title="North Gate Briefing Starts 15 Mins Early",
            message="All Registration Greeters for SHF-1001 please gather at Kiosk A by 07:45 AM for QR scanner sync.",
            priority=Announcement.PRIORITY_SCHEDULE,
            event=e_summit,
            zone=z_north,
            created_by=lead_north,
        )
        Announcement.objects.create(
            code="ANN-0002",
            title="1 Seat Remaining on Zero-Waste Crew (SHF-1003)",
            message="East Lawn Eco Hub has just 1 open slot left for the afternoon block. Sign up before capacity locks!",
            priority=Announcement.PRIORITY_URGENT,
            event=e_summit,
            zone=z_eco,
            created_by=organizer,
        )

        # 7. Seed Audit Trail
        AuditLog.objects.create(
            action="SHIFT_CREATED",
            actor=organizer,
            actor_username=organizer.username,
            entity_type="Shift",
            entity_id=s1.code,
            old_state={},
            new_state={"capacity": s1.capacity, "status": s1.status},
            result=AuditLog.RESULT_SUCCESS,
            reason="Initial event roster published",
        )
        AuditLog.objects.create(
            action="SHIFT_SIGNUP",
            actor=vol_ananya,
            actor_username=vol_ananya.username,
            entity_type="Shift",
            entity_id=s1.code,
            old_state={"confirmed": 0, "vacancies": 4},
            new_state={"confirmed": 1, "vacancies": 3, "signup_code": sg1.code},
            result=AuditLog.RESULT_SUCCESS,
            reason="Confirmed VOL-0005 for SHF-1001",
        )
        AuditLog.objects.create(
            action="USER_REGISTERED",
            actor=vol_pending,
            actor_username=vol_pending.username,
            entity_type="User",
            entity_id=vol_pending.username,
            old_state={},
            new_state={"role": "VOLUNTEER", "requested_role": "ZONE_LEAD", "role_approved": False},
            result=AuditLog.RESULT_SUCCESS,
            reason="Awaiting coordinator review for Zone Lead role",
        )

        self.stdout.write(self.style.SUCCESS("Seeded VolunteerConnect demo dataset successfully!"))
