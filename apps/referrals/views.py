from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render
from django.views.generic import DetailView, ListView, View

from apps.core.policies import can_access_clinical_phi

from .access import can_review_referrals, get_referral_or_404
from .forms import ReferralConvertForm, ReferralForm, ReferralReviewForm
from .models import Referral, ReferralPriorityChoices, ReferralStatusChoices
from .selectors import ReferralSearchFilter, get_authorized_referrals_queryset
from .services import convert_referral_to_patient, create_referral


class ReferralListView(LoginRequiredMixin, ListView):
    model = Referral
    template_name = "referrals/referral_list.html"
    context_object_name = "referrals"
    paginate_by = 20

    def get_queryset(self):
        filters = ReferralSearchFilter.from_request(self.request)
        return get_authorized_referrals_queryset(self.request.user, filters)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        filters = ReferralSearchFilter.from_request(self.request)
        context.update(filters.to_context())
        context["status_choices"] = ReferralStatusChoices.choices
        context["priority_choices"] = ReferralPriorityChoices.choices
        context["clinical_access"] = can_access_clinical_phi(self.request.user)
        return context


class ReferralDetailView(LoginRequiredMixin, DetailView):
    model = Referral
    template_name = "referrals/referral_detail.html"
    context_object_name = "referral"

    def get_context_data(self, **kwargs):
        from apps.accounts.models import RoleChoices, StaffProfile

        context = super().get_context_data(**kwargs)
        context["review_form"] = ReferralReviewForm(instance=self.object)
        context["convert_form"] = ReferralConvertForm()
        context["can_review"] = can_review_referrals(self.request.user)
        context["clinical_access"] = can_access_clinical_phi(self.request.user)
        context["triage_clinicians"] = (
            StaffProfile.objects.filter(
                role__in=[RoleChoices.DOCTOR, RoleChoices.CLINICAL_OFFICER, RoleChoices.NURSE],
                is_active_staff=True,
            )
            .select_related("user")
            .order_by("role", "user__first_name")
        )
        return context

    def get_object(self, queryset=None):
        return get_referral_or_404(self.request.user, self.kwargs["pk"])


class ReferralCreateView(LoginRequiredMixin, View):
    def get(self, request):
        if getattr(request.user, "is_pharmacist", False):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied("Pharmacists are not authorized to create referrals.")
        from apps.patients.constants import HOSPICE_DIAGNOSES

        clinical_access = can_access_clinical_phi(request.user)
        form = ReferralForm(clinical_access=clinical_access)
        return render(
            request,
            "referrals/referral_form.html",
            {
                "form": form,
                "is_create": True,
                "clinical_access": clinical_access,
                "hospice_diagnoses": HOSPICE_DIAGNOSES,
            },
        )

    def post(self, request):
        if getattr(request.user, "is_pharmacist", False):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied("Pharmacists are not authorized to create referrals.")
        clinical_access = can_access_clinical_phi(request.user)
        form = ReferralForm(request.POST, clinical_access=clinical_access)
        if form.is_valid():
            cd = form.cleaned_data
            primary_diag = cd["primary_diagnosis"] if clinical_access else "Pending Clinical Review"
            reason_for_ref = (
                cd["reason_for_referral"] if clinical_access else "Palliative care intake evaluation requested."
            )
            clinical_sum = cd.get("clinical_summary", "") if clinical_access else ""
            current_meds = cd.get("current_medications", "") if clinical_access else ""

            handled = {
                "patient_name",
                "referring_facility",
                "primary_diagnosis",
                "reason_for_referral",
                "clinical_summary",
                "current_medications",
            }
            referral = create_referral(
                patient_name=cd["patient_name"],
                referring_facility=cd["referring_facility"],
                primary_diagnosis=primary_diag,
                reason_for_referral=reason_for_ref,
                clinical_summary=clinical_sum,
                current_medications=current_meds,
                created_by=request.user,
                **{key: value for key, value in cd.items() if key not in handled},
            )
            messages.success(request, f"Referral {referral.referral_number} registered successfully.")
            return redirect("referrals:referral_detail", pk=referral.pk)
        return render(
            request,
            "referrals/referral_form.html",
            {"form": form, "is_create": True, "clinical_access": clinical_access},
        )


class ReferralReviewView(LoginRequiredMixin, View):
    def post(self, request, pk):
        if not can_review_referrals(request.user):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied("Only clinical and management staff may review referrals.")
        referral = get_referral_or_404(request.user, pk)
        from django.utils import timezone

        updated_referral = None
        if can_access_clinical_phi(request.user):
            form = ReferralReviewForm(request.POST, instance=referral)
            if form.is_valid():
                rev = form.save(commit=False)
                rev.assigned_reviewer = request.user
                rev.reviewed_at = timezone.now()
                rev.save()
                updated_referral = rev
                messages.success(
                    request, f"Referral {referral.referral_number} review updated to {rev.get_status_display()}."
                )
        else:
            status = request.POST.get("status")
            if status in ReferralStatusChoices.values:
                referral.status = status
                referral.assigned_reviewer = request.user
                referral.reviewed_at = timezone.now()
                referral.save(update_fields=["status", "assigned_reviewer", "reviewed_at", "updated_at"])
                updated_referral = referral
                messages.success(
                    request,
                    f"Referral {referral.referral_number} triage status updated to {referral.get_status_display()}.",
                )

        if updated_referral and updated_referral.created_by and updated_referral.created_by_id != request.user.pk:
            from django.urls import reverse

            from apps.notifications.models import Notification, NotificationTypeChoices

            Notification.objects.create(
                recipient=updated_referral.created_by,
                notification_type=NotificationTypeChoices.PENDING_REFERRAL,
                title=f"Referral {updated_referral.get_status_display()}: {updated_referral.patient_name}",
                message=(
                    f"{request.user.display_name} updated referral {updated_referral.referral_number} "
                    f"({updated_referral.patient_name}) to '{updated_referral.get_status_display()}'."
                ),
                link_url=reverse("referrals:referral_detail", kwargs={"pk": updated_referral.pk}),
            )
        return redirect("referrals:referral_detail", pk=referral.pk)


class ReferralConvertView(LoginRequiredMixin, View):
    """
    Converts accepted referral into a registered patient and active care episode.
    Requires explicit assignment of primary nurse and primary doctor.
    """

    def post(self, request, pk):
        if not can_review_referrals(request.user):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied("Only clinical and management staff may convert referrals.")
        referral = get_referral_or_404(request.user, pk)
        if referral.status == ReferralStatusChoices.CONVERTED and referral.converted_patient:
            messages.info(request, "This referral has already been converted to a patient record.")
            return redirect("patients:patient_detail", pk=referral.converted_patient.pk)

        form = ReferralConvertForm(request.POST)
        if form.is_valid():
            primary_nurse = form.cleaned_data["primary_nurse"]
            primary_doctor = form.cleaned_data["primary_doctor"]
            patient = convert_referral_to_patient(
                referral=referral,
                user=request.user,
                primary_nurse=primary_nurse,
                primary_doctor=primary_doctor,
            )
            if referral.created_by and referral.created_by_id != request.user.pk:
                from django.urls import reverse

                from apps.notifications.models import Notification, NotificationTypeChoices

                Notification.objects.create(
                    recipient=referral.created_by,
                    notification_type=NotificationTypeChoices.NEW_PATIENT_REGISTERED,
                    title=f"Referral Completed & Registered: {patient.full_name}",
                    message=(
                        f"{request.user.display_name} completed triage for referral {referral.referral_number} "
                        f"and registered {patient.full_name} ({patient.hospice_number}) with an assigned care team."
                    ),
                    link_url=reverse("patients:patient_detail", kwargs={"pk": patient.pk}),
                )
            messages.success(
                request,
                f"Successfully converted referral into patient {patient.full_name} ({patient.hospice_number}) with assigned primary care team.",
            )
            return redirect("patients:patient_detail", pk=patient.pk)

        # If form validation fails, redirect with error
        err_msg = "Care team assignment is required: " + "; ".join([f"{f}: {e[0]}" for f, e in form.errors.items()])
        messages.error(request, err_msg)
        return redirect("referrals:referral_detail", pk=referral.pk)


class ReferralAssignClinicianView(LoginRequiredMixin, View):
    """
    Allows Front Desk Receptionists (and clinical/management staff) to route an incoming referral
    to a specific Doctor, Clinical Officer, or Palliative Care Nurse for clinical triage.
    """

    def post(self, request, pk):
        from django.core.exceptions import PermissionDenied
        from django.urls import reverse

        from apps.accounts.models import RoleChoices, StaffProfile
        from apps.audit.models import AuditAction
        from apps.audit.services import log_audit_event
        from apps.notifications.models import Notification, NotificationTypeChoices

        if getattr(request.user, "is_pharmacist", False):
            raise PermissionDenied("Pharmacists are not authorized to route referrals.")

        referral = get_referral_or_404(request.user, pk)
        if referral.status not in (ReferralStatusChoices.RECEIVED, ReferralStatusChoices.UNDER_REVIEW):
            messages.warning(request, "Only open referrals awaiting triage can be reassigned.")
            return redirect("referrals:referral_detail", pk=referral.pk)

        reviewer_id = request.POST.get("assigned_reviewer", "").strip()
        clinician_profile = (
            StaffProfile.objects.filter(
                user_id=reviewer_id,
                role__in=[RoleChoices.DOCTOR, RoleChoices.CLINICAL_OFFICER, RoleChoices.NURSE],
                is_active_staff=True,
            )
            .select_related("user")
            .first()
        )
        if not clinician_profile:
            messages.error(request, "Please select an active Doctor, Clinical Officer, or Nurse.")
            return redirect("referrals:referral_detail", pk=referral.pk)

        previous_reviewer = referral.assigned_reviewer
        is_reassignment = previous_reviewer is not None and previous_reviewer.pk != clinician_profile.user.pk

        referral.assigned_reviewer = clinician_profile.user
        referral.save(update_fields=["assigned_reviewer", "updated_at"])

        log_audit_event(
            action=AuditAction.UPDATE,
            resource_type="Referral",
            resource_id=str(referral.pk),
            summary=(
                f"{'Reassigned' if is_reassignment else 'Routed'} referral {referral.referral_number} ({referral.patient_name}) "
                f"to {clinician_profile.user.display_name} ({clinician_profile.get_role_display()}) for clinical triage."
            ),
            user=request.user,
        )

        ref_url = reverse("referrals:referral_detail", kwargs={"pk": referral.pk})
        Notification.objects.create(
            recipient=clinician_profile.user,
            notification_type=NotificationTypeChoices.PENDING_REFERRAL,
            title=(
                f"Referral Reassigned to You: {referral.patient_name}"
                if is_reassignment
                else f"Referral Assigned for Triage: {referral.patient_name}"
            ),
            message=(
                f"{request.user.display_name} {'reassigned' if is_reassignment else 'routed'} incoming referral "
                f"{referral.referral_number} from {referral.referring_facility or 'referring source'} to you for clinical triage."
            ),
            link_url=ref_url,
        )

        if is_reassignment and previous_reviewer is not None:
            Notification.objects.create(
                recipient=previous_reviewer,
                notification_type=NotificationTypeChoices.PENDING_REFERRAL,
                title=f"Referral Reassigned: {referral.patient_name}",
                message=(
                    f"{request.user.display_name} reassigned referral {referral.referral_number} "
                    f"({referral.patient_name}) to {clinician_profile.user.display_name}."
                ),
                link_url=ref_url,
            )

        messages.success(
            request,
            f"Referral {referral.referral_number} assigned to {clinician_profile.user.display_name} for clinical triage.",
        )
        return redirect("referrals:referral_detail", pk=referral.pk)
