from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.generic import ListView, TemplateView

from apps.accounts.models import StaffProfile
from apps.accounts.permissions import ManagerRequiredMixin

from .forms import HOSPITAL_DEPARTMENTS, LeaveRequestForm, ShiftAssignmentForm, StaffCredentialForm
from .models import (
    LeaveRequest,
    LeaveStatusChoices,
    ShiftAssignment,
    ShiftStatusChoices,
    StaffCredential,
)
from .services import (
    assign_shift,
    cancel_leave_request,
    clock_in_shift,
    clock_out_shift,
    create_staff_credential,
    get_or_create_leave_balance,
    review_leave_request,
    submit_leave_request,
)


class WorkforceDashboardView(LoginRequiredMixin, TemplateView):
    """Unified Staff & Workforce Command Hub (role-aware for Managers and All Staff)."""

    template_name = "staff/workforce_dashboard.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        today = timezone.localdate()
        in_30_days = today + timedelta(days=30)
        staff_profile = getattr(user, "staff_profile", None)

        today_shifts = (
            ShiftAssignment.objects.filter(shift_date=today)
            .select_related("staff_profile__user", "shift_template")
            .order_by("shift_template__start_time", "staff_profile__user__first_name")
        )
        on_duty_count = today_shifts.filter(status=ShiftStatusChoices.CHECKED_IN).count()
        scheduled_today_count = today_shifts.count()

        my_balance = get_or_create_leave_balance(staff_profile, year=today.year) if staff_profile else None
        my_today_shift = (
            today_shifts.filter(staff_profile=staff_profile).first() if staff_profile else None
        )
        my_upcoming_shifts = (
            ShiftAssignment.objects.filter(staff_profile=staff_profile, shift_date__gte=today)
            .select_related("shift_template")
            .order_by("shift_date", "shift_template__start_time")[:5]
            if staff_profile
            else []
        )

        if user.is_manager:
            pending_leaves = (
                LeaveRequest.objects.filter(status=LeaveStatusChoices.PENDING)
                .select_related("staff_profile__user", "relief_staff__user")
                .order_by("start_date")[:6]
            )
            pending_leave_count = LeaveRequest.objects.filter(status=LeaveStatusChoices.PENDING).count()
            expiring_credentials = (
                StaffCredential.objects.filter(expiry_date__lte=in_30_days)
                .select_related("staff_profile__user")
                .order_by("expiry_date")[:6]
            )
            expiring_credentials_count = StaffCredential.objects.filter(expiry_date__lte=in_30_days).count()
            total_active_staff = StaffProfile.objects.filter(user__is_active=True).count()
        else:
            pending_leaves = (
                LeaveRequest.objects.filter(staff_profile=staff_profile)
                .select_related("relief_staff__user", "reviewed_by")
                .order_by("-created_at")[:5]
                if staff_profile
                else []
            )
            pending_leave_count = (
                LeaveRequest.objects.filter(staff_profile=staff_profile, status=LeaveStatusChoices.PENDING).count()
                if staff_profile
                else 0
            )
            expiring_credentials = (
                StaffCredential.objects.filter(staff_profile=staff_profile)
                .order_by("expiry_date")[:5]
                if staff_profile
                else []
            )
            expiring_credentials_count = (
                StaffCredential.objects.filter(staff_profile=staff_profile, expiry_date__lte=in_30_days).count()
                if staff_profile
                else 0
            )
            total_active_staff = StaffProfile.objects.filter(user__is_active=True).count()

        ctx.update(
            {
                "today": today,
                "today_shifts": today_shifts[:10],
                "on_duty_count": on_duty_count,
                "scheduled_today_count": scheduled_today_count,
                "my_balance": my_balance,
                "my_today_shift": my_today_shift,
                "my_upcoming_shifts": my_upcoming_shifts,
                "pending_leaves": pending_leaves,
                "pending_leave_count": pending_leave_count,
                "expiring_credentials": expiring_credentials,
                "expiring_credentials_count": expiring_credentials_count,
                "total_active_staff": total_active_staff,
            }
        )
        return ctx


class RosterListView(LoginRequiredMixin, ListView):
    """Hospital Duty Roster & Shift Attendance Register."""

    model = ShiftAssignment
    template_name = "staff/roster_list.html"
    context_object_name = "shifts"
    paginate_by = 15

    def get_queryset(self):
        today = timezone.localdate()
        qs = ShiftAssignment.objects.select_related("staff_profile__user", "shift_template", "assigned_by")

        scope = self.request.GET.get("scope", "upcoming")
        if scope == "today":
            qs = qs.filter(shift_date=today)
        elif scope == "week":
            qs = qs.filter(shift_date__gte=today, shift_date__lte=today + timedelta(days=7))
        elif scope == "mine":
            staff_profile = getattr(self.request.user, "staff_profile", None)
            qs = qs.filter(staff_profile=staff_profile) if staff_profile else qs.none()
        elif scope == "upcoming":
            qs = qs.filter(shift_date__gte=today)
        # scope == "all" returns full history

        department = self.request.GET.get("department", "").strip()
        if department:
            qs = qs.filter(department=department)

        status = self.request.GET.get("status", "").strip()
        if status:
            qs = qs.filter(status=status)

        staff_id = self.request.GET.get("staff", "").strip()
        if staff_id:
            qs = qs.filter(staff_profile_id=staff_id)

        return qs.order_by("shift_date", "shift_template__start_time")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["scope"] = self.request.GET.get("scope", "upcoming")
        ctx["selected_department"] = self.request.GET.get("department", "")
        ctx["selected_status"] = self.request.GET.get("status", "")
        ctx["selected_staff"] = self.request.GET.get("staff", "")
        ctx["departments"] = [d[0] for d in HOSPITAL_DEPARTMENTS]
        ctx["status_choices"] = ShiftStatusChoices.choices
        ctx["staff_list"] = StaffProfile.objects.select_related("user").filter(user__is_active=True)
        if self.request.user.is_manager:
            ctx["assign_form"] = ShiftAssignmentForm(initial={"shift_date": timezone.localdate()})
        return ctx


class AssignShiftView(LoginRequiredMixin, ManagerRequiredMixin, View):
    """Manager-only endpoint to assign a staff member to a shift with conflict validation."""

    def post(self, request, *args, **kwargs):
        form = ShiftAssignmentForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                assign_shift(
                    staff_profile=cd["staff_profile"],
                    shift_template=cd["shift_template"],
                    shift_date=cd["shift_date"],
                    department=cd["department"],
                    assigned_by=request.user,
                    notes=cd.get("notes", ""),
                    request=request,
                )
                messages.success(
                    request,
                    f"Assigned {cd['staff_profile'].user.display_name} to {cd['shift_template'].name} on {cd['shift_date']}.",
                )
            except ValidationError as exc:
                messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
        else:
            messages.error(request, "Please correct the shift assignment details and try again.")
        return redirect("staff:roster_list")


class ShiftClockView(LoginRequiredMixin, View):
    """Staff self-service (or manager override) Clock-In / Clock-Out action."""

    def post(self, request, pk, *args, **kwargs):
        shift = get_object_or_404(ShiftAssignment.objects.select_related("staff_profile__user", "shift_template"), pk=pk)
        action = request.POST.get("action", "").strip().lower()
        try:
            if action == "in":
                clock_in_shift(shift, user=request.user, request=request)
                messages.success(request, f"Clocked IN for {shift.shift_template.name} ({shift.department}).")
            elif action == "out":
                clock_out_shift(shift, user=request.user, request=request)
                messages.success(request, f"Clocked OUT of {shift.shift_template.name}. Shift marked completed.")
            else:
                messages.error(request, "Invalid clock action.")
        except (ValidationError, PermissionDenied) as exc:
            if isinstance(exc, PermissionDenied):
                raise
            messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))

        next_url = request.POST.get("next", "")
        if next_url and next_url.startswith("/staff/"):
            return redirect(next_url)
        return redirect("staff:roster_list")


class LeaveListView(LoginRequiredMixin, ListView):
    """Leave Applications & Manager Approval Queue."""

    model = LeaveRequest
    template_name = "staff/leave_list.html"
    context_object_name = "leave_requests"
    paginate_by = 15

    def get_queryset(self):
        user = self.request.user
        qs = LeaveRequest.objects.select_related("staff_profile__user", "relief_staff__user", "reviewed_by")
        if not user.is_manager:
            staff_profile = getattr(user, "staff_profile", None)
            qs = qs.filter(staff_profile=staff_profile) if staff_profile else qs.none()

        status = self.request.GET.get("status", "").strip()
        if status:
            qs = qs.filter(status=status)

        return qs.order_by("-created_at")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        staff_profile = getattr(self.request.user, "staff_profile", None)
        today = timezone.localdate()
        ctx["selected_status"] = self.request.GET.get("status", "")
        ctx["status_choices"] = LeaveStatusChoices.choices
        ctx["my_balance"] = get_or_create_leave_balance(staff_profile, year=today.year) if staff_profile else None
        ctx["leave_form"] = LeaveRequestForm(current_staff_profile=staff_profile)
        if self.request.user.is_manager:
            ctx["pending_count"] = LeaveRequest.objects.filter(status=LeaveStatusChoices.PENDING).count()
        return ctx


class ApplyLeaveView(LoginRequiredMixin, View):
    """Submit a new leave application."""

    def post(self, request, *args, **kwargs):
        staff_profile = getattr(request.user, "staff_profile", None)
        if not staff_profile:
            messages.error(request, "Your account does not have an associated staff profile.")
            return redirect("staff:leave_list")

        form = LeaveRequestForm(request.POST, current_staff_profile=staff_profile)
        if form.is_valid():
            cd = form.cleaned_data
            try:
                leave_req = submit_leave_request(
                    staff_profile=staff_profile,
                    leave_type=cd["leave_type"],
                    start_date=cd["start_date"],
                    end_date=cd["end_date"],
                    reason=cd["reason"],
                    relief_staff=cd.get("relief_staff"),
                    request=request,
                )
                messages.success(
                    request,
                    f"Leave application submitted ({leave_req.total_days} day(s)). Operations Management has been notified.",
                )
            except ValidationError as exc:
                messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
        else:
            messages.error(request, "Please check the leave dates and required fields.")
        return redirect("staff:leave_list")


class ReviewLeaveView(LoginRequiredMixin, ManagerRequiredMixin, View):
    """Manager-only Approve / Reject endpoint for staff leave applications."""

    def post(self, request, pk, *args, **kwargs):
        leave_req = get_object_or_404(LeaveRequest.objects.select_related("staff_profile__user"), pk=pk)
        decision = request.POST.get("decision", "").strip().lower()
        review_notes = request.POST.get("review_notes", "")

        if decision not in {"approve", "reject"}:
            messages.error(request, "Invalid review decision.")
            return redirect("staff:leave_list")

        try:
            review_leave_request(
                leave_req,
                approve=(decision == "approve"),
                reviewer=request.user,
                review_notes=review_notes,
                request=request,
            )
            verb = "approved" if decision == "approve" else "rejected"
            messages.success(
                request,
                f"Leave request for {leave_req.staff_profile.user.display_name} has been {verb}.",
            )
        except ValidationError as exc:
            messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))

        next_url = request.POST.get("next", "")
        if next_url and next_url.startswith("/staff/"):
            return redirect(next_url)
        return redirect("staff:leave_list")


class CancelLeaveView(LoginRequiredMixin, View):
    """Cancel a pending leave request."""

    def post(self, request, pk, *args, **kwargs):
        leave_req = get_object_or_404(LeaveRequest.objects.select_related("staff_profile__user"), pk=pk)
        try:
            cancel_leave_request(leave_req, user=request.user, request=request)
            messages.info(request, "Leave application cancelled.")
        except ValidationError as exc:
            messages.error(request, exc.message if hasattr(exc, "message") else "; ".join(exc.messages))
        return redirect("staff:leave_list")


class CredentialListView(LoginRequiredMixin, ListView):
    """Professional Licensing & Credential Expiry Register (KMPDC, NCK, PPB, COC, BLS/ACLS)."""

    model = StaffCredential
    template_name = "staff/credentials_list.html"
    context_object_name = "credentials"
    paginate_by = 15

    def get_queryset(self):
        user = self.request.user
        today = timezone.localdate()
        qs = StaffCredential.objects.select_related("staff_profile__user")
        if not user.is_manager:
            staff_profile = getattr(user, "staff_profile", None)
            qs = qs.filter(staff_profile=staff_profile) if staff_profile else qs.none()

        state = self.request.GET.get("state", "").strip()
        if state == "expired":
            qs = qs.filter(expiry_date__lt=today)
        elif state == "expiring":
            qs = qs.filter(expiry_date__gte=today, expiry_date__lte=today + timedelta(days=30))
        elif state == "valid":
            qs = qs.filter(expiry_date__gt=today + timedelta(days=30))

        return qs.order_by("expiry_date")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["selected_state"] = self.request.GET.get("state", "")
        if self.request.user.is_manager:
            ctx["credential_form"] = StaffCredentialForm()
        return ctx


class AddCredentialView(LoginRequiredMixin, ManagerRequiredMixin, View):
    """Manager-only endpoint to record a professional license or contract."""

    def post(self, request, *args, **kwargs):
        form = StaffCredentialForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            create_staff_credential(
                staff_profile=cd["staff_profile"],
                credential_type=cd["credential_type"],
                issuing_body=cd.get("issuing_body", ""),
                license_number=cd["license_number"],
                issue_date=cd.get("issue_date"),
                expiry_date=cd["expiry_date"],
                notes=cd.get("notes", ""),
                created_by=request.user,
                request=request,
            )
            messages.success(
                request,
                f"Added credential {cd['license_number']} for {cd['staff_profile'].user.display_name}.",
            )
        else:
            messages.error(request, "Please fill in all required credential fields.")
        return redirect(reverse("staff:credential_list"))
