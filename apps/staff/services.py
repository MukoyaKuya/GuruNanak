from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import RoleChoices
from apps.audit.models import AuditAction
from apps.audit.services import log_audit_event
from apps.notifications.models import Notification, NotificationTypeChoices

from .models import (
    LeaveBalance,
    LeaveRequest,
    LeaveStatusChoices,
    LeaveTypeChoices,
    ShiftAssignment,
    ShiftStatusChoices,
    StaffCredential,
)

User = get_user_model()


def get_or_create_leave_balance(staff_profile, year: int | None = None) -> LeaveBalance:
    target_year = year or timezone.localdate().year
    balance, _ = LeaveBalance.objects.get_or_create(
        staff_profile=staff_profile,
        year=target_year,
        defaults={"annual_entitlement_days": 21},
    )
    return balance


def _notify_managers(*, title: str, message: str, link_url: str) -> None:
    managers = User.objects.filter(
        Q(is_superuser=True) | Q(staff_profile__role__in=[RoleChoices.MANAGER, RoleChoices.ADMINISTRATOR]),
        is_active=True,
    ).distinct()
    notifications = [
        Notification(
            recipient=mgr,
            notification_type=NotificationTypeChoices.CLINICAL_ALERT,
            title=title,
            message=message,
            link_url=link_url,
        )
        for mgr in managers
    ]
    if notifications:
        Notification.objects.bulk_create(notifications)


@transaction.atomic
def assign_shift(
    *,
    staff_profile,
    shift_template,
    shift_date,
    department: str,
    assigned_by,
    notes: str = "",
    request=None,
) -> ShiftAssignment:
    if ShiftAssignment.objects.filter(
        staff_profile=staff_profile,
        shift_date=shift_date,
        shift_template=shift_template,
    ).exists():
        raise ValidationError(
            f"{staff_profile.user.display_name} is already assigned to {shift_template.name} on {shift_date}."
        )

    overlapping_leave = (
        LeaveRequest.objects.filter(
            staff_profile=staff_profile,
            status=LeaveStatusChoices.APPROVED,
            start_date__lte=shift_date,
            end_date__gte=shift_date,
        )
        .select_related("staff_profile__user")
        .first()
    )
    if overlapping_leave:
        raise ValidationError(
            f"Conflict: {staff_profile.user.display_name} is on approved "
            f"{overlapping_leave.get_leave_type_display()} ({overlapping_leave.start_date} to {overlapping_leave.end_date})."
        )

    shift = ShiftAssignment.objects.create(
        staff_profile=staff_profile,
        shift_template=shift_template,
        shift_date=shift_date,
        department=department,
        assigned_by=assigned_by,
        notes=notes,
    )

    Notification.objects.create(
        recipient=staff_profile.user,
        notification_type=NotificationTypeChoices.CLINICAL_ALERT,
        title=f"New Shift Assigned: {shift_template.name}",
        message=(
            f"You have been rostered for {shift_template.name} on {shift_date.strftime('%d %b %Y')} "
            f"in {department}."
        ),
        link_url="/staff/roster/",
    )

    log_audit_event(
        action=AuditAction.CREATE,
        resource_type="ShiftAssignment",
        resource_id=str(shift.id),
        summary=f"Assigned {staff_profile.user.display_name} to {shift_template.name} on {shift_date} ({department})",
        user=assigned_by,
        request=request,
        metadata={"department": department, "shift_date": str(shift_date), "template": shift_template.code},
    )
    return shift


@transaction.atomic
def clock_in_shift(shift: ShiftAssignment, *, user, request=None) -> ShiftAssignment:
    if shift.staff_profile.user_id != user.id and not user.is_manager:
        raise PermissionDenied("You can only clock in for your own shift.")
    if shift.status != ShiftStatusChoices.SCHEDULED:
        raise ValidationError("Only scheduled shifts can be clocked in.")

    shift.clock_in_at = timezone.now()
    shift.status = ShiftStatusChoices.CHECKED_IN
    shift.save(update_fields=["clock_in_at", "status", "updated_at"])

    log_audit_event(
        action=AuditAction.UPDATE,
        resource_type="ShiftAssignment",
        resource_id=str(shift.id),
        summary=f"{shift.staff_profile.user.display_name} clocked in for {shift.shift_template.name} ({shift.shift_date})",
        user=user,
        request=request,
    )
    return shift


@transaction.atomic
def clock_out_shift(shift: ShiftAssignment, *, user, request=None) -> ShiftAssignment:
    if shift.staff_profile.user_id != user.id and not user.is_manager:
        raise PermissionDenied("You can only clock out of your own shift.")
    if shift.status != ShiftStatusChoices.CHECKED_IN:
        raise ValidationError("Only active (checked-in) shifts can be clocked out.")

    shift.clock_out_at = timezone.now()
    shift.status = ShiftStatusChoices.COMPLETED
    shift.save(update_fields=["clock_out_at", "status", "updated_at"])

    log_audit_event(
        action=AuditAction.UPDATE,
        resource_type="ShiftAssignment",
        resource_id=str(shift.id),
        summary=f"{shift.staff_profile.user.display_name} clocked out of {shift.shift_template.name} ({shift.shift_date})",
        user=user,
        request=request,
    )
    return shift


@transaction.atomic
def submit_leave_request(
    *,
    staff_profile,
    leave_type: str,
    start_date,
    end_date,
    reason: str,
    relief_staff=None,
    request=None,
) -> LeaveRequest:
    if end_date < start_date:
        raise ValidationError("End date cannot be earlier than start date.")

    total_days = (end_date - start_date).days + 1

    if relief_staff and relief_staff.id == staff_profile.id:
        raise ValidationError("You cannot nominate yourself as your own relief colleague.")

    overlap = LeaveRequest.objects.filter(
        staff_profile=staff_profile,
        status__in=[LeaveStatusChoices.PENDING, LeaveStatusChoices.APPROVED],
        start_date__lte=end_date,
        end_date__gte=start_date,
    ).exists()
    if overlap:
        raise ValidationError("You already have a pending or approved leave request covering these dates.")

    balance = get_or_create_leave_balance(staff_profile, year=start_date.year)
    if leave_type == LeaveTypeChoices.ANNUAL and total_days > balance.annual_days_remaining:
        raise ValidationError(
            f"Insufficient annual leave balance: requested {total_days} day(s), "
            f"but only {balance.annual_days_remaining} day(s) remaining for {start_date.year}."
        )

    leave_req = LeaveRequest.objects.create(
        staff_profile=staff_profile,
        leave_type=leave_type,
        start_date=start_date,
        end_date=end_date,
        total_days=total_days,
        relief_staff=relief_staff,
        reason=reason.strip(),
        status=LeaveStatusChoices.PENDING,
    )

    _notify_managers(
        title=f"Leave Request: {staff_profile.user.display_name}",
        message=(
            f"{staff_profile.user.display_name} applied for {total_days} day(s) of "
            f"{leave_req.get_leave_type_display()} ({start_date.strftime('%d %b')}–{end_date.strftime('%d %b %Y')})."
        ),
        link_url="/staff/leave/",
    )

    if relief_staff:
        Notification.objects.create(
            recipient=relief_staff.user,
            notification_type=NotificationTypeChoices.CLINICAL_ALERT,
            title=f"Relief Cover Nomination: {staff_profile.user.display_name}",
            message=(
                f"{staff_profile.user.display_name} nominated you as relief cover for "
                f"{start_date.strftime('%d %b')}–{end_date.strftime('%d %b %Y')} (pending manager approval)."
            ),
            link_url="/staff/leave/",
        )

    log_audit_event(
        action=AuditAction.CREATE,
        resource_type="LeaveRequest",
        resource_id=str(leave_req.id),
        summary=(
            f"{staff_profile.user.display_name} submitted {leave_req.get_leave_type_display()} "
            f"request ({total_days}d: {start_date} to {end_date})"
        ),
        user=staff_profile.user,
        request=request,
    )
    return leave_req


@transaction.atomic
def review_leave_request(
    leave_request: LeaveRequest,
    *,
    approve: bool,
    reviewer,
    review_notes: str = "",
    request=None,
) -> LeaveRequest:
    if leave_request.status != LeaveStatusChoices.PENDING:
        raise ValidationError("Only pending leave requests can be reviewed.")

    leave_request.status = LeaveStatusChoices.APPROVED if approve else LeaveStatusChoices.REJECTED
    leave_request.reviewed_by = reviewer
    leave_request.reviewed_at = timezone.now()
    leave_request.review_notes = review_notes.strip()
    leave_request.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_notes", "updated_at"])

    if approve:
        balance = get_or_create_leave_balance(leave_request.staff_profile, year=leave_request.start_date.year)
        if leave_request.leave_type == LeaveTypeChoices.ANNUAL:
            balance.annual_days_used += leave_request.total_days
        elif leave_request.leave_type == LeaveTypeChoices.SICK:
            balance.sick_days_used += leave_request.total_days
        else:
            balance.other_days_used += leave_request.total_days
        balance.save(update_fields=["annual_days_used", "sick_days_used", "other_days_used", "updated_at"])

    decision_label = "Approved" if approve else "Rejected"
    Notification.objects.create(
        recipient=leave_request.staff_profile.user,
        notification_type=NotificationTypeChoices.CLINICAL_ALERT,
        title=f"Leave Request {decision_label}",
        message=(
            f"Your {leave_request.get_leave_type_display()} request "
            f"({leave_request.start_date.strftime('%d %b')}–{leave_request.end_date.strftime('%d %b %Y')}) "
            f"was {decision_label.lower()} by {reviewer.display_name}."
            + (f" Note: {review_notes.strip()}" if review_notes.strip() else "")
        ),
        link_url="/staff/leave/",
    )

    if approve and leave_request.relief_staff:
        Notification.objects.create(
            recipient=leave_request.relief_staff.user,
            notification_type=NotificationTypeChoices.CLINICAL_ALERT,
            title=f"Confirmed Relief Cover: {leave_request.staff_profile.user.display_name}",
            message=(
                f"Leave for {leave_request.staff_profile.user.display_name} "
                f"({leave_request.start_date.strftime('%d %b')}–{leave_request.end_date.strftime('%d %b %Y')}) "
                f"has been approved. You are listed as relief cover."
            ),
            link_url="/staff/roster/",
        )

    log_audit_event(
        action=AuditAction.UPDATE,
        resource_type="LeaveRequest",
        resource_id=str(leave_request.id),
        summary=(
            f"{reviewer.display_name} {decision_label.lower()} {leave_request.staff_profile.user.display_name}'s "
            f"{leave_request.get_leave_type_display()} ({leave_request.total_days}d)"
        ),
        user=reviewer,
        request=request,
    )
    return leave_request


@transaction.atomic
def cancel_leave_request(leave_request: LeaveRequest, *, user, request=None) -> LeaveRequest:
    if leave_request.staff_profile.user_id != user.id and not user.is_manager:
        raise PermissionDenied("You can only cancel your own leave requests.")
    if leave_request.status != LeaveStatusChoices.PENDING:
        raise ValidationError("Only pending leave requests can be cancelled.")

    leave_request.status = LeaveStatusChoices.CANCELLED
    leave_request.save(update_fields=["status", "updated_at"])

    log_audit_event(
        action=AuditAction.UPDATE,
        resource_type="LeaveRequest",
        resource_id=str(leave_request.id),
        summary=f"{user.display_name} cancelled leave request ({leave_request.start_date} to {leave_request.end_date})",
        user=user,
        request=request,
    )
    return leave_request


@transaction.atomic
def create_staff_credential(
    *,
    staff_profile,
    credential_type: str,
    issuing_body: str,
    license_number: str,
    issue_date,
    expiry_date,
    notes: str = "",
    created_by,
    request=None,
) -> StaffCredential:
    cred = StaffCredential.objects.create(
        staff_profile=staff_profile,
        credential_type=credential_type,
        issuing_body=issuing_body.strip(),
        license_number=license_number.strip(),
        issue_date=issue_date,
        expiry_date=expiry_date,
        notes=notes.strip(),
    )
    log_audit_event(
        action=AuditAction.CREATE,
        resource_type="StaffCredential",
        resource_id=str(cred.id),
        summary=(
            f"Recorded {cred.get_credential_type_display()} ({cred.license_number}) "
            f"for {staff_profile.user.display_name} (expires {expiry_date})"
        ),
        user=created_by,
        request=request,
    )
    return cred
