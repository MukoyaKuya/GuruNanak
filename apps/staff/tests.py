from datetime import time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import RoleChoices, StaffProfile
from apps.notifications.models import Notification
from apps.staff.models import (
    CredentialTypeChoices,
    LeaveBalance,
    LeaveStatusChoices,
    LeaveTypeChoices,
    ShiftStatusChoices,
    ShiftTemplate,
    StaffCredential,
)
from apps.staff.services import assign_shift, review_leave_request, submit_leave_request

User = get_user_model()


class StaffManagementWorkflowTests(TestCase):
    def setUp(self):
        self.manager = User.objects.create_user(
            username="ops_mgr",
            email="ops_mgr@gurunanakhospital.org",
            password="Password123!#",  # noqa: S106
            first_name="Amina",
            last_name="Patel",
        )
        self.manager_profile = StaffProfile.objects.create(user=self.manager, role=RoleChoices.MANAGER)

        self.nurse = User.objects.create_user(
            username="ward_nurse",
            email="ward_nurse@gurunanakhospital.org",
            password="Password123!#",  # noqa: S106
            first_name="Grace",
            last_name="Wanjiku",
        )
        self.nurse_profile = StaffProfile.objects.create(user=self.nurse, role=RoleChoices.NURSE)

        self.doctor = User.objects.create_user(
            username="ward_doc",
            email="ward_doc@gurunanakhospital.org",
            password="Password123!#",  # noqa: S106
            first_name="David",
            last_name="Mwangi",
        )
        self.doctor_profile = StaffProfile.objects.create(user=self.doctor, role=RoleChoices.DOCTOR)

        self.morning_tpl = ShiftTemplate.objects.create(
            name="Morning Shift",
            code="MORNING",
            start_time=time(7, 0),
            end_time=time(15, 0),
            duration_hours=Decimal("8.0"),
        )
        self.today = timezone.localdate()

    def test_leave_application_approval_deducts_balance_and_blocks_shift_conflict(self):
        start = self.today + timedelta(days=5)
        end = self.today + timedelta(days=7)  # 3 days

        leave_req = submit_leave_request(
            staff_profile=self.nurse_profile,
            leave_type=LeaveTypeChoices.ANNUAL,
            start_date=start,
            end_date=end,
            reason="Family rest",
            relief_staff=self.doctor_profile,
        )
        self.assertEqual(leave_req.total_days, 3)
        self.assertEqual(leave_req.status, LeaveStatusChoices.PENDING)
        # Manager and relief colleague were notified
        self.assertTrue(Notification.objects.filter(recipient=self.manager, link_url="/staff/leave/").exists())
        self.assertTrue(Notification.objects.filter(recipient=self.doctor, link_url="/staff/leave/").exists())

        # Manager approves leave
        review_leave_request(leave_req, approve=True, reviewer=self.manager, review_notes="Approved")
        leave_req.refresh_from_db()
        self.assertEqual(leave_req.status, LeaveStatusChoices.APPROVED)

        balance = LeaveBalance.objects.get(staff_profile=self.nurse_profile, year=start.year)
        self.assertEqual(balance.annual_days_used, 3)
        self.assertEqual(balance.annual_days_remaining, 18)
        self.assertTrue(Notification.objects.filter(recipient=self.nurse, title="Leave Request Approved").exists())

        # Assigning a shift during approved leave must raise ValidationError
        with self.assertRaises(ValidationError):
            assign_shift(
                staff_profile=self.nurse_profile,
                shift_template=self.morning_tpl,
                shift_date=self.today + timedelta(days=6),
                department="Emergency & Trauma (24/7)",
                assigned_by=self.manager,
            )

    def test_shift_clock_in_out_and_views_rbac(self):
        shift = assign_shift(
            staff_profile=self.nurse_profile,
            shift_template=self.morning_tpl,
            shift_date=self.today,
            department="Emergency & Trauma (24/7)",
            assigned_by=self.manager,
        )
        StaffCredential.objects.create(
            staff_profile=self.nurse_profile,
            credential_type=CredentialTypeChoices.NCK,
            issuing_body="NCK",
            license_number="NCK/TEST/001",
            expiry_date=self.today + timedelta(days=15),
        )

        # Nurse can access all 4 staff pages and clock in/out of own shift
        nurse_client = Client()
        nurse_client.force_login(self.nurse)
        for url_name in ("staff:dashboard", "staff:roster_list", "staff:leave_list", "staff:credential_list"):
            resp = nurse_client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200, f"Expected 200 for {url_name}")

        resp_in = nurse_client.post(reverse("staff:shift_clock", args=[shift.id]), {"action": "in"})
        self.assertEqual(resp_in.status_code, 302)
        shift.refresh_from_db()
        self.assertEqual(shift.status, ShiftStatusChoices.CHECKED_IN)
        self.assertIsNotNone(shift.clock_in_at)

        resp_out = nurse_client.post(reverse("staff:shift_clock", args=[shift.id]), {"action": "out"})
        self.assertEqual(resp_out.status_code, 302)
        shift.refresh_from_db()
        self.assertEqual(shift.status, ShiftStatusChoices.COMPLETED)
        self.assertIsNotNone(shift.clock_out_at)

        # Nurse CANNOT assign shifts or add credentials (403 Forbidden)
        resp_forbidden_assign = nurse_client.post(reverse("staff:assign_shift"), {})
        self.assertEqual(resp_forbidden_assign.status_code, 403)

        resp_forbidden_cred = nurse_client.post(reverse("staff:add_credential"), {})
        self.assertEqual(resp_forbidden_cred.status_code, 403)

        # Manager CAN view all 4 pages with 200 OK
        mgr_client = Client()
        mgr_client.force_login(self.manager)
        for url_name in ("staff:dashboard", "staff:roster_list", "staff:leave_list", "staff:credential_list"):
            resp = mgr_client.get(reverse(url_name))
            self.assertEqual(resp.status_code, 200, f"Expected 200 for manager on {url_name}")
