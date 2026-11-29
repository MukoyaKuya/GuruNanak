import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import StaffProfile


class ShiftStatusChoices(models.TextChoices):
    SCHEDULED = "SCHEDULED", _("Scheduled")
    CHECKED_IN = "CHECKED_IN", _("On Duty (Checked In)")
    COMPLETED = "COMPLETED", _("Completed")
    SWAPPED = "SWAPPED", _("Swapped")
    ABSENT = "ABSENT", _("Absent / No-Show")


class LeaveTypeChoices(models.TextChoices):
    ANNUAL = "ANNUAL", _("Annual Leave")
    SICK = "SICK", _("Sick Leave")
    MATERNITY = "MATERNITY", _("Maternity Leave")
    PATERNITY = "PATERNITY", _("Paternity Leave")
    COMPASSIONATE = "COMPASSIONATE", _("Compassionate Leave")
    STUDY = "STUDY", _("Study / CME Leave")
    UNPAID = "UNPAID", _("Unpaid Leave")


class LeaveStatusChoices(models.TextChoices):
    PENDING = "PENDING", _("Pending Approval")
    APPROVED = "APPROVED", _("Approved")
    REJECTED = "REJECTED", _("Rejected")
    CANCELLED = "CANCELLED", _("Cancelled")


class CredentialTypeChoices(models.TextChoices):
    KMPDC = "KMPDC", _("KMPDC Medical License")
    NCK = "NCK", _("NCK Nursing License")
    PPB = "PPB", _("PPB Pharmacist License")
    COC = "COC", _("Clinical Officers Council (COC)")
    BLS_ACLS = "BLS_ACLS", _("BLS / ACLS Certification")
    CONTRACT = "CONTRACT", _("Employment Contract")
    OTHER = "OTHER", _("Other Professional Credential")


class ShiftTemplate(models.Model):
    """Standard reusable hospital shift definitions (Morning, Afternoon, Night, On-Call)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=80, unique=True)
    code = models.CharField(max_length=20, unique=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    duration_hours = models.DecimalField(max_digits=4, decimal_places=1, default=8.0)
    badge_color = models.CharField(max_length=20, default="blue")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["start_time", "name"]

    def __str__(self):
        return f"{self.name} ({self.start_time.strftime('%H:%M')}–{self.end_time.strftime('%H:%M')})"


class ShiftAssignment(models.Model):
    """Scheduled duty roster entry with built-in clock-in / clock-out attendance tracking."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    staff_profile = models.ForeignKey(StaffProfile, on_delete=models.CASCADE, related_name="shift_assignments")
    shift_template = models.ForeignKey(ShiftTemplate, on_delete=models.PROTECT, related_name="assignments")
    shift_date = models.DateField(db_index=True)
    department = models.CharField(max_length=100, default="Outpatient & General Clinic")
    status = models.CharField(
        max_length=20, choices=ShiftStatusChoices.choices, default=ShiftStatusChoices.SCHEDULED, db_index=True
    )
    clock_in_at = models.DateTimeField(null=True, blank=True)
    clock_out_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_shifts"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["shift_date", "shift_template__start_time"]
        constraints = [
            models.UniqueConstraint(
                fields=["staff_profile", "shift_date", "shift_template"],
                name="unique_staff_shift_per_day",
            )
        ]

    def __str__(self):
        return f"{self.staff_profile.user.display_name} — {self.shift_template.name} ({self.shift_date})"


class LeaveBalance(models.Model):
    """Annual leave entitlement & usage balance per staff member per calendar year."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    staff_profile = models.ForeignKey(StaffProfile, on_delete=models.CASCADE, related_name="leave_balances")
    year = models.PositiveIntegerField(default=2026)
    annual_entitlement_days = models.PositiveIntegerField(default=21)
    annual_days_used = models.PositiveIntegerField(default=0)
    sick_days_used = models.PositiveIntegerField(default=0)
    other_days_used = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-year", "staff_profile"]
        constraints = [
            models.UniqueConstraint(fields=["staff_profile", "year"], name="unique_leave_balance_per_year")
        ]

    @property
    def annual_days_remaining(self) -> int:
        return max(0, self.annual_entitlement_days - self.annual_days_used)

    def __str__(self):
        return f"{self.staff_profile.user.display_name} ({self.year}): {self.annual_days_remaining}d left"


class LeaveRequest(models.Model):
    """Staff leave application with relief handover and Operations Manager approval workflow."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    staff_profile = models.ForeignKey(StaffProfile, on_delete=models.CASCADE, related_name="leave_requests")
    leave_type = models.CharField(max_length=20, choices=LeaveTypeChoices.choices, default=LeaveTypeChoices.ANNUAL)
    start_date = models.DateField(db_index=True)
    end_date = models.DateField(db_index=True)
    total_days = models.PositiveIntegerField(default=1)
    relief_staff = models.ForeignKey(
        StaffProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="relief_cover_requests",
        help_text=_("Colleague nominated to cover duties during leave"),
    )
    reason = models.TextField()
    status = models.CharField(
        max_length=20, choices=LeaveStatusChoices.choices, default=LeaveStatusChoices.PENDING, db_index=True
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_leaves"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(end_date__gte=models.F("start_date")), name="leave_end_gte_start"),
            models.CheckConstraint(condition=models.Q(total_days__gt=0), name="leave_days_positive"),
        ]

    def __str__(self):
        return f"{self.staff_profile.user.display_name} — {self.get_leave_type_display()} ({self.start_date} to {self.end_date})"


class StaffCredential(models.Model):
    """Professional licensing, practicing certificates (KMPDC/NCK/PPB/COC), and contract expiry tracking."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    staff_profile = models.ForeignKey(StaffProfile, on_delete=models.CASCADE, related_name="credentials")
    credential_type = models.CharField(max_length=20, choices=CredentialTypeChoices.choices)
    issuing_body = models.CharField(max_length=120, blank=True)
    license_number = models.CharField(max_length=80)
    issue_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(db_index=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["expiry_date", "staff_profile"]

    @property
    def days_to_expiry(self) -> int:
        return (self.expiry_date - timezone.localdate()).days

    @property
    def expiry_status(self) -> str:
        days = self.days_to_expiry
        if days < 0:
            return "EXPIRED"
        if days <= 30:
            return "EXPIRING_SOON"
        return "VALID"

    def __str__(self):
        return f"{self.staff_profile.user.display_name} — {self.get_credential_type_display()} ({self.license_number})"
