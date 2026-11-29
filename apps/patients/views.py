import datetime
import json
from mimetypes import guess_type

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.generic import DetailView, ListView, UpdateView, View

from apps.accounts.models import RoleChoices
from apps.audit.models import AuditAction
from apps.audit.services import log_audit_event
from apps.core.mixins import HtmxTemplateMixin
from apps.reporting.charting import chart_json

from .access import (
    authorized_patient_queryset,
    can_access_clinical_phi,
    can_manage_all_patients,
    can_register_patients,
    can_schedule_appointments,
    get_authorized_patient_or_404,
    get_operational_patient_or_404,
    is_operations_manager,
)
from .constants import HOSPICE_DIAGNOSES
from .forms import PatientRegistrationForm, PatientUpdateForm, ReceptionistPatientUpdateForm
from .identity import find_lookalikes
from .locations import KENYA_LOCATIONS
from .models import HospitalWardChoices, Patient, PatientStatusChoices
from .pdf_report import generate_patient_comprehensive_report_pdf
from .selectors import PatientSearchFilter, get_patient_directory_queryset
from .services import (
    register_patient,
)


class PatientListView(LoginRequiredMixin, HtmxTemplateMixin, ListView):
    model = Patient
    template_name = "patients/patient_list.html"
    partial_template_name = "patients/partials/patient_table_partial.html"
    context_object_name = "patients"
    paginate_by = 20

    def get_queryset(self):
        filters = PatientSearchFilter.from_request(self.request)
        return get_patient_directory_queryset(self.request.user, filters)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        filters = PatientSearchFilter.from_request(self.request)
        context.update(filters.to_context())
        context["is_pharmacist"] = getattr(user, "role", "") == RoleChoices.PHARMACIST
        context["is_receptionist"] = can_register_patients(user) and not can_access_clinical_phi(user)
        context["clinical_access"] = can_access_clinical_phi(user)
        context["can_view_master_registry"] = bool(
            can_manage_all_patients(user) or getattr(user, "is_receptionist", False)
        )
        for p in context["patients"]:
            p.lookalike_count = len(find_lookalikes(p))
        context["status_choices"] = PatientStatusChoices.choices
        context["sex_choices"] = [
            ("F", "Female"),
            ("M", "Male"),
            ("O", "Other"),
            ("U", "Unknown"),
        ]
        context["years"] = list(range(2026, 2014, -1))
        if can_manage_all_patients(user):
            context["master_total_count"] = Patient.objects.count()
        elif getattr(user, "is_receptionist", False):
            context["master_total_count"] = Patient.objects.exclude(status=PatientStatusChoices.CLOSED).count()
        else:
            context["master_total_count"] = authorized_patient_queryset(user).count()
        if can_access_clinical_phi(user) or getattr(user, "role", "") == RoleChoices.PHARMACIST:
            context["caseload_count"] = authorized_patient_queryset(user).count()
        else:
            context["caseload_count"] = Patient.objects.filter(status=PatientStatusChoices.ACTIVE).count()
        return context


class PatientDetailView(LoginRequiredMixin, DetailView):
    """
    Patient 360° Workspace - Central clinical cockpit for Guru Nanak Hospital staff.
    """

    model = Patient
    template_name = "patients/patient_detail.html"
    context_object_name = "patient"

    def get_object(self, queryset=None):
        obj = get_operational_patient_or_404(self.request.user, self.kwargs["pk"])
        # Audit log record access
        log_audit_event(
            action=AuditAction.VIEW,
            resource_type="Patient",
            resource_id=str(obj.id),
            summary=f"Viewed patient record for {obj.full_name} ({obj.hospice_number})",
            user=self.request.user,
        )
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        patient = self.object
        user = self.request.user
        is_pharmacist = getattr(user, "role", "") == RoleChoices.PHARMACIST
        is_manager = is_operations_manager(user)
        clinical_access = can_access_clinical_phi(user)
        can_schedule = can_schedule_appointments(user)

        context["clinical_access"] = clinical_access
        context["is_pharmacist"] = is_pharmacist
        context["lookalikes"] = find_lookalikes(patient, user=user)
        context["same_ward_lookalikes"] = [m for m in context["lookalikes"] if m.same_ward]
        context["ward_choices"] = HospitalWardChoices.choices
        context["can_assign_bed"] = can_assign_bed(user)
        context["is_operations_manager"] = is_manager
        context["can_schedule"] = can_schedule
        context["can_view_diagnosis"] = clinical_access

        if not clinical_access:
            context["assessments"] = []
            context["recent_assessments"] = []
            context["encounters"] = []
            context["recent_encounters"] = []
            if is_pharmacist:
                meds = list(patient.medications.select_related("prescriber").order_by("-status", "-start_date")[:100])
                context["medications"] = meds
                context["active_medications"] = [m for m in meds if m.status == "ACTIVE"]
                context["dispenses"] = list(
                    patient.stock_movements.select_related("stock_item", "recorded_by").order_by("-created_at")[:50]
                )
            else:
                context["medications"] = []
                context["active_medications"] = []
                context["dispenses"] = []
            context["active_care_plan"] = None
            context["care_plan"] = None
            context["care_plans"] = []
            context["active_episode"] = None
            context["care_team"] = []
            context["recent_symptoms"] = []
            context["symptom_trends_json"] = "{}"
            context["upcoming_appointments"] = (
                patient.appointments.filter(status__in=["SCHEDULED", "CONFIRMED"])
                .select_related("staff_member")
                .order_by("scheduled_date", "scheduled_time")[:5]
                if can_schedule
                else []
            )
            context["documents"] = []
            context["communications"] = []
            return context

        # Structured Assessments (Available for full Access-parity clinical dossier)
        assessments = list(
            patient.assessments.select_related("assessor").order_by("-assessment_date", "-created_at")[:100]
        )
        context["assessments"] = assessments
        context["recent_assessments"] = assessments[:10]

        # Encounters (Full list & recent)
        encounters = list(
            patient.encounters.select_related("recorded_by").order_by("-encounter_date", "-created_at")[:100]
        )
        context["encounters"] = encounters
        context["recent_encounters"] = encounters[:10]

        # Medications
        medications = list(patient.medications.select_related("prescriber").order_by("-status", "-start_date")[:100])
        context["medications"] = medications
        context["active_medications"] = [m for m in medications if m.status == "ACTIVE"]
        context["dispenses"] = list(
            patient.stock_movements.select_related("stock_item", "recorded_by").order_by("-created_at")[:50]
        )

        # Active care plan & care team
        context["active_care_plan"] = patient.care_plans.filter(status="ACTIVE").first()
        context["care_plan"] = context["active_care_plan"]
        context["care_plans"] = list(patient.care_plans.select_related("created_by").order_by("-created_at")[:20])
        context["active_episode"] = patient.episodes.filter(status="ACTIVE").first()
        if context["active_episode"]:
            context["care_team"] = list(
                context["active_episode"]
                .team_members.filter(end_date__isnull=True)
                .select_related("staff_member__user")
            )
        else:
            context["care_team"] = []

        # Recent Symptoms (last 5)
        symptoms = list(patient.symptom_records.select_related("recorded_by").order_by("-recorded_at")[:10])
        context["recent_symptoms"] = symptoms

        # Symptom trends for Chart.js
        trend_records = list(reversed(symptoms))
        dates = [r.recorded_at.strftime("%d %b") for r in trend_records]
        distress_scores = [r.total_distress_score for r in trend_records]
        pain_scores = [r.pain_score_val or 0 for r in trend_records]
        context["symptom_trends_json"] = chart_json(
            {
                "dates": dates,
                "distress_scores": distress_scores,
                "pain_scores": pain_scores,
            }
        )

        # Upcoming Appointments
        context["upcoming_appointments"] = (
            patient.appointments.filter(status__in=["SCHEDULED", "CONFIRMED"])
            .select_related("staff_member")
            .order_by("scheduled_date", "scheduled_time")[:5]
            if can_schedule
            else []
        )

        # Documents & Communications
        context["documents"] = patient.documents.select_related("uploaded_by").order_by("-uploaded_at")[:10]
        context["communications"] = patient.communications.select_related("recorded_by").order_by(
            "-communication_date"
        )[:10]

        return context


def kenya_locations_api(request):
    """
    Public / internal JSON API endpoint returning Kenya Counties, Sub-Counties, and Wards.
    """
    return JsonResponse(KENYA_LOCATIONS, safe=False)


class PatientCreateView(LoginRequiredMixin, View):
    def get(self, request):
        if not can_register_patients(request.user):
            from django.core.exceptions import PermissionDenied

            raise PermissionDenied(
                "Only Front Desk Receptionists and Administrators are authorized to register new intake patients."
            )
        from .services import generate_next_ip_op_number

        suggested_ip_op = generate_next_ip_op_number()
        form = PatientRegistrationForm(initial={"ip_op_number": suggested_ip_op})
        clinical_access = can_access_clinical_phi(request.user)
        return render(
            request,
            "patients/patient_form.html",
            {
                "form": form,
                "is_create": True,
                "suggested_ip_op_number": suggested_ip_op,
                "clinical_access": clinical_access,
                "kenya_locations_json": json.dumps(KENYA_LOCATIONS),
                "hospice_diagnoses": HOSPICE_DIAGNOSES,
            },
        )

    def post(self, request):
        if not can_register_patients(request.user):
            raise PermissionDenied(
                "Only Front Desk Receptionists and Administrators are authorized to register new intake patients."
            )
        clinical_access = can_access_clinical_phi(request.user)
        form = PatientRegistrationForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            hiv_status = cd.get("hiv_status", "") if clinical_access else ""
            primary_diagnosis = cd.get("primary_diagnosis", "") if clinical_access else ""
            allergies = cd.get("allergies", "") if clinical_access else ""
            clinical_alerts = cd.get("clinical_alerts", "") if clinical_access else ""
            chief_complaint = cd.get("chief_complaint", "") if clinical_access else ""
            past_medical_history = cd.get("past_medical_history", "") if clinical_access else ""
            family_history = cd.get("family_history", "") if clinical_access else ""
            drug_history = cd.get("drug_history", "") if clinical_access else ""

            try:
                patient = register_patient(
                    first_name=cd["first_name"],
                    last_name=cd["last_name"],
                    middle_name=cd.get("middle_name", ""),
                    ip_op_number=cd.get("ip_op_number", ""),
                    daycare_number=cd.get("daycare_number", ""),
                    hiv_status=hiv_status,
                    referred_by=cd.get("referred_by", ""),
                    date_of_birth=cd.get("date_of_birth"),
                    sex=cd.get("sex", "F"),
                    identification_type=cd.get("identification_type", "NATIONAL_ID"),
                    identification_number=cd.get("identification_number", ""),
                    phone_number=cd.get("phone_number", ""),
                    alternative_phone=cd.get("alternative_phone", ""),
                    email=cd.get("email", ""),
                    address=cd.get("address", ""),
                    county=cd.get("county", "Nairobi"),
                    sub_county=cd.get("sub_county", ""),
                    ward=cd.get("ward", ""),
                    landmark=cd.get("landmark", ""),
                    preferred_language=cd.get("preferred_language", "English"),
                    marital_status=cd.get("marital_status", "MARRIED"),
                    religion=cd.get("religion", ""),
                    occupation=cd.get("occupation", ""),
                    primary_diagnosis=primary_diagnosis,
                    allergies=allergies,
                    clinical_alerts=clinical_alerts,
                    notes=cd.get("notes", ""),
                    created_by=request.user,
                    nok_name=cd.get("nok_name", ""),
                    nok_relationship=cd.get("nok_relationship", ""),
                    nok_phone=cd.get("nok_phone", ""),
                    nok_county=cd.get("nok_county", "Nairobi"),
                    nok_sub_county=cd.get("nok_sub_county", ""),
                    nok_ward=cd.get("nok_ward", ""),
                    nok_nearest_stage=cd.get("nok_nearest_stage", ""),
                    nok_address=cd.get("nok_address", ""),
                    nok_age=cd.get("nok_age"),
                    nok_gender=cd.get("nok_gender", ""),
                    caregiver_name=cd.get("caregiver_name", ""),
                    caregiver_relationship=cd.get("caregiver_relationship", ""),
                    caregiver_phone=cd.get("caregiver_phone", ""),
                    caregiver_county=cd.get("caregiver_county", "Nairobi"),
                    caregiver_sub_county=cd.get("caregiver_sub_county", ""),
                    caregiver_ward=cd.get("caregiver_ward", ""),
                    caregiver_nearest_stage=cd.get("caregiver_nearest_stage", ""),
                    caregiver_address=cd.get("caregiver_address", ""),
                    caregiver_age=cd.get("caregiver_age"),
                    caregiver_gender=cd.get("caregiver_gender", ""),
                    caregiver_notes=cd.get("caregiver_notes", ""),
                    chief_complaint=chief_complaint,
                    past_medical_history=past_medical_history,
                    family_history=family_history,
                    drug_history=drug_history,
                    primary_nurse=cd.get("primary_nurse"),
                    primary_doctor=cd.get("primary_doctor"),
                    require_care_team=True,
                    consultation_fee=cd.get("consultation_fee", 1200.00),
                    payment_method=cd.get("payment_method", "M-PESA (Paybill 981234)"),
                    payment_reference=cd.get("payment_reference", ""),
                )
                pay_ref_display = cd.get("payment_reference")
                ref_msg = (
                    f" Consultation Fee of KES 1,200 recorded (Ref: {pay_ref_display})." if pay_ref_display else ""
                )
                messages.success(
                    request,
                    f"Patient {patient.full_name} registered successfully with Hospice ID {patient.hospice_number}.{ref_msg}",
                )
                return redirect("patients:patient_detail", pk=patient.pk)
            except ValidationError as e:
                form.add_error(None, e)
        return render(
            request,
            "patients/patient_form.html",
            {
                "form": form,
                "is_create": True,
                "clinical_access": clinical_access,
                "kenya_locations_json": json.dumps(KENYA_LOCATIONS),
                "hospice_diagnoses": HOSPICE_DIAGNOSES,
            },
        )


class PatientUpdateView(LoginRequiredMixin, UpdateView):
    model = Patient
    template_name = "patients/patient_form.html"

    def get_form_class(self):
        if can_access_clinical_phi(self.request.user):
            return PatientUpdateForm
        return ReceptionistPatientUpdateForm

    def get_object(self, queryset=None):
        if not (
            can_register_patients(self.request.user)
            or can_access_clinical_phi(self.request.user)
            or can_manage_all_patients(self.request.user)
        ):
            raise PermissionDenied("Only receptionists, clinical and management staff may edit patient records.")
        return get_operational_patient_or_404(self.request.user, self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["kenya_locations_json"] = json.dumps(KENYA_LOCATIONS)
        context["hospice_diagnoses"] = HOSPICE_DIAGNOSES
        context["is_create"] = False
        context["clinical_access"] = can_access_clinical_phi(self.request.user)
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        log_audit_event(
            action=AuditAction.UPDATE,
            resource_type="Patient",
            resource_id=str(self.object.id),
            summary=f"Updated details for patient {self.object.full_name}",
            user=self.request.user,
        )
        messages.success(self.request, f"Patient {self.object.full_name} updated successfully.")
        return response

    def get_success_url(self):
        return reverse("patients:patient_detail", kwargs={"pk": self.object.pk})


class PatientIDCardView(LoginRequiredMixin, DetailView):
    """
    Printable / Downloadable Patient Hospice ID Card.
    Accessible exclusively to Front Desk Receptionists and Administration.
    """

    model = Patient
    template_name = "patients/patient_id_card.html"
    context_object_name = "patient"

    def get_object(self, queryset=None):
        if not (can_register_patients(self.request.user) or can_manage_all_patients(self.request.user)):
            raise PermissionDenied("Patient ID cards can only be printed and issued by Front Desk Receptionists.")

        obj = get_operational_patient_or_404(self.request.user, self.kwargs["pk"])
        log_audit_event(
            action=AuditAction.VIEW,
            resource_type="PatientIDCard",
            resource_id=str(obj.id),
            summary=f"Generated / printed Patient ID card for {obj.full_name} ({obj.hospice_number})",
            user=self.request.user,
        )
        return obj


class PatientPhotoUploadView(LoginRequiredMixin, View):
    """
    Allows Receptionists (only) to upload or update patient identification photographs.
    """

    def post(self, request, pk):
        if not (can_register_patients(request.user) or can_manage_all_patients(request.user)):
            raise PermissionDenied(
                "Only Front Desk Receptionists are authorized to upload or update patient identification photographs."
            )

        patient = get_operational_patient_or_404(request.user, pk)
        if "photo" in request.FILES:
            photo_file = request.FILES["photo"]
            from apps.documents.malware import scan_uploaded_file

            try:
                scan_uploaded_file(photo_file)
                patient.photo = photo_file
                patient.save(update_fields=["photo", "updated_at"])

                log_audit_event(
                    action=AuditAction.UPDATE,
                    resource_type="PatientPhoto",
                    resource_id=str(patient.id),
                    summary=f"Uploaded identification photograph for patient {patient.full_name} ({patient.hospice_number})",
                    user=request.user,
                )
                messages.success(
                    request, f"Patient identification photograph updated successfully for {patient.full_name}."
                )
            except ValidationError as exc:
                err_msg = ", ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
                messages.error(request, err_msg)
        else:
            messages.error(request, "No photograph file was provided.")

        return redirect("patients:patient_detail", pk=patient.pk)


class PatientPhotoView(LoginRequiredMixin, View):
    """Serve an identification photograph only after patient authorization."""

    def get(self, request, pk):
        patient = get_operational_patient_or_404(request.user, pk)
        if not patient.photo:
            raise Http404("This patient has no photograph.")

        try:
            photo_file = patient.photo.open("rb")
        except (FileNotFoundError, ValueError, OSError):
            raise Http404("Photograph file not found.") from None

        content_type = guess_type(patient.photo.name)[0] or "application/octet-stream"
        response = FileResponse(photo_file, content_type=content_type)
        response["Cache-Control"] = "private, no-store, max-age=0, must-revalidate"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class PatientRequestDeleteView(LoginRequiredMixin, View):
    """
    Handle deletion requests for patients.
    Staff submit a reason, creating a PatientDeletionRequest for Operations Management approval.
    """

    def post(self, request, pk):
        patient = get_operational_patient_or_404(request.user, pk)
        reason = request.POST.get("reason", "").strip()

        if not reason:
            messages.error(request, "Please provide a reason for the deletion request.")
            return redirect("patients:patient_update", pk=patient.pk)

        from apps.operations.models import DeletionRequestStatusChoices, PatientDeletionRequest

        # Check if there is already a pending deletion request
        existing = PatientDeletionRequest.objects.filter(
            patient=patient, status=DeletionRequestStatusChoices.PENDING
        ).first()

        if existing:
            messages.warning(
                request, f"A deletion request for {patient.full_name} is already pending Operations Management review."
            )
            return redirect("patients:patient_detail", pk=patient.pk)

        deletion_req = PatientDeletionRequest.objects.create(
            patient=patient,
            patient_id_copy=patient.pk,
            patient_name=patient.full_name,
            hospice_number=patient.hospice_number,
            ip_op_number=patient.ip_op_number,
            requested_by=request.user,
            reason=reason,
            status=DeletionRequestStatusChoices.PENDING,
        )

        log_audit_event(
            action=AuditAction.UPDATE,
            resource_type="PatientDeletionRequest",
            resource_id=str(deletion_req.id),
            summary=f"Submitted deletion request for patient {patient.full_name} ({patient.hospice_number}). Reason: {reason}",
            user=request.user,
        )

        from apps.notifications.services import notify_operations_of_deletion_request

        notify_operations_of_deletion_request(deletion_req=deletion_req, request_type="patient")

        messages.success(
            request,
            f"Deletion request for {patient.full_name} ({patient.hospice_number}) has been submitted to Operations Management for approval.",
        )
        return redirect("patients:patient_detail", pk=patient.pk)


def patient_search_api(request):
    """Fast JSON search endpoint for typeahead comboboxes across clinical forms."""
    if not request.user.is_authenticated:
        return JsonResponse({"results": []}, status=401)

    is_clinical = (
        can_access_clinical_phi(request.user) and getattr(request.user, "role", "") != RoleChoices.PHARMACIST
    ) or can_manage_all_patients(request.user)
    q = request.GET.get("q", "").strip()

    if can_manage_all_patients(request.user):
        base_qs = Patient.objects.all()
    elif can_register_patients(request.user):
        base_qs = Patient.objects.exclude(status=PatientStatusChoices.CLOSED)
    else:
        base_qs = authorized_patient_queryset(request.user).exclude(status=PatientStatusChoices.CLOSED)

    if not q:
        patients = base_qs.order_by("-registration_date", "-created_at")[:20]
    else:
        terms = q.split()
        qs = base_qs
        for term in terms:
            clean_term = term.strip()
            if clean_term:
                filters = (
                    Q(first_name__icontains=clean_term)
                    | Q(last_name__icontains=clean_term)
                    | Q(middle_name__icontains=clean_term)
                    | Q(hospice_number__icontains=clean_term)
                    | Q(ip_op_number__icontains=clean_term)
                    | Q(identification_number__icontains=clean_term)
                    | Q(phone_number__icontains=clean_term)
                    | Q(alternative_phone__icontains=clean_term)
                    | Q(county__icontains=clean_term)
                    | Q(sub_county__icontains=clean_term)
                )
                if is_clinical:
                    filters |= Q(primary_diagnosis__icontains=clean_term)
                qs = qs.filter(filters)
        patients = qs.order_by("-registration_date", "-created_at")[:60]

    results = [
        {
            "id": str(p.id),
            "full_name": p.full_name,
            "hospice_number": p.hospice_number,
            "primary_diagnosis": (p.primary_diagnosis or "") if is_clinical else "",
            "age": p.age or "",
            "sex": p.get_sex_display() if hasattr(p, "get_sex_display") else "",
            "status": p.get_status_display() if hasattr(p, "get_status_display") else "Active",
            "ip_op_number": p.ip_op_number,
            "date_of_birth": p.date_of_birth.strftime("%d/%m/%Y") if p.date_of_birth else "",
            "hospital_ward": p.get_hospital_ward_display() if p.hospital_ward else "",
            "bed_number": p.bed_number,
            "lookalike_count": len(find_lookalikes(p)),
        }
        for p in patients
    ]
    return JsonResponse({"results": results, "count": len(results)})


class PatientReportPDFView(LoginRequiredMixin, View):
    """
    Renders and downloads a comprehensive, professionally styled Clinical Patient Report PDF.
    Restricted to clinical care staff and administrators (hidden and blocked for receptionist-only role).
    """

    def get(self, request, pk):
        if not (can_access_clinical_phi(request.user) or can_manage_all_patients(request.user)):
            raise PermissionDenied("Clinical Patient Report PDF is restricted to clinical care staff and management.")

        patient = get_authorized_patient_or_404(request.user, pk)

        log_audit_event(
            action=AuditAction.VIEW,
            resource_type="PatientClinicalReportPDF",
            resource_id=str(patient.id),
            summary=f"Downloaded comprehensive clinical PDF report for {patient.full_name} ({patient.hospice_number})",
            user=request.user,
        )

        pdf_buffer = generate_patient_comprehensive_report_pdf(patient, requesting_user=request.user)
        safe_hospice_no = patient.hospice_number.replace(" ", "_").replace("/", "_")
        filename = f"Clinical_Report_{safe_hospice_no}_{timezone.now().strftime('%Y%m%d')}.pdf"

        response = FileResponse(pdf_buffer, content_type="application/pdf")
        response["Content-Disposition"] = f'inline; filename="{filename}"'
        response["Cache-Control"] = "private, no-store, max-age=0, must-revalidate"
        response["X-Content-Type-Options"] = "nosniff"
        return response


def can_assign_bed(user) -> bool:
    """Front desk, clinical staff and managers may admit / move patients between beds."""
    return bool(
        user
        and user.is_authenticated
        and (can_register_patients(user) or can_access_clinical_phi(user) or can_manage_all_patients(user))
    )


class PatientBedAssignView(LoginRequiredMixin, View):
    """Admit a patient to a ward/bed, move them, or clear the bed (discharge from ward)."""

    def post(self, request, pk):
        if not can_assign_bed(request.user):
            raise PermissionDenied("You are not authorised to assign ward beds.")
        patient = get_operational_patient_or_404(request.user, pk)
        ward = request.POST.get("hospital_ward", "").strip()
        bed = request.POST.get("bed_number", "").strip()[:20]

        if ward and ward not in HospitalWardChoices.values:
            messages.error(request, "Unknown hospital ward.")
            return redirect(_safe_next(request, patient))
        if ward and bed:
            occupant = Patient.objects.filter(hospital_ward=ward, bed_number__iexact=bed).exclude(pk=patient.pk).first()
            if occupant:
                messages.error(
                    request,
                    f"Bed {bed} on {HospitalWardChoices(ward).label} is already occupied by "
                    f"{occupant.full_name} ({occupant.hospice_number}).",
                )
                return redirect(_safe_next(request, patient))

        previous = _bed_label(patient)
        patient.hospital_ward = ward
        patient.bed_number = bed if ward else ""
        patient.save(update_fields=["hospital_ward", "bed_number", "updated_at"])
        current = _bed_label(patient)
        log_audit_event(
            action=AuditAction.UPDATE,
            resource_type="PatientBedAssignment",
            resource_id=str(patient.id),
            summary=f"Bed for {patient.hospice_number}: {previous} -> {current}",
            user=request.user,
            request=request,
        )

        same_ward = find_lookalikes(patient, ward_only=True)
        if same_ward:
            names = ", ".join(f"{m.patient.full_name} ({m.patient.hospice_number})" for m in same_ward)
            messages.warning(
                request,
                f"NAME ALERT: {patient.full_name} now shares {current.split(',')[0]} with look-alike "
                f"patient(s): {names}. Use name-alert wristbands and confirm ID before every intervention.",
            )
        else:
            messages.success(request, f"{patient.full_name}: {current}.")
        return redirect(_safe_next(request, patient))


def _safe_next(request, patient) -> str:
    from django.utils.http import url_has_allowed_host_and_scheme

    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(
        nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return nxt
    return reverse("patients:patient_detail", args=[patient.pk])


def _bed_label(patient) -> str:
    if not patient.hospital_ward:
        return "Not admitted"
    bed = f", Bed {patient.bed_number}" if patient.bed_number else ""
    return f"{patient.get_hospital_ward_display()}{bed}"


class WardBoardView(LoginRequiredMixin, View):
    """
    Live ward census with look-alike name alerts.

    Patients sharing a ward with a look-alike are grouped under a colour-coded alert so
    staff can see at a glance who could be confused with whom.
    """

    template_name = "patients/ward_board.html"

    def get(self, request):
        user = request.user
        if not can_assign_bed(user):
            raise PermissionDenied("The ward board is restricted to clinical, front-desk and management staff.")
        clinical_ids = (
            set(authorized_patient_queryset(user).values_list("pk", flat=True))
            if can_access_clinical_phi(user)
            else set()
        )
        admitted = list(
            Patient.objects.exclude(hospital_ward="")
            .filter(status__in=[PatientStatusChoices.ACTIVE, PatientStatusChoices.INACTIVE])
            .order_by("hospital_ward", "bed_number", "last_name")
        )
        selected = request.GET.get("ward", "")
        wards = []
        alert_total = 0
        for code, label in HospitalWardChoices.choices:
            if selected and code != selected:
                continue
            patients = [p for p in admitted if p.hospital_ward == code]
            group_of: dict = {}
            groups: list[list] = []
            for p in patients:
                matches = find_lookalikes(p, ward_only=True)
                p.ward_lookalikes = matches
                p.show_diagnosis = p.pk in clinical_ids
                if matches and p.pk not in group_of:
                    members = [p.pk] + [m.patient.pk for m in matches]
                    idx = next((group_of[m] for m in members if m in group_of), None)
                    if idx is None:
                        idx = len(groups)
                        groups.append([])
                    for m in members:
                        group_of.setdefault(m, idx)
            for p in patients:
                p.alert_group = group_of.get(p.pk)
                if p.alert_group is not None:
                    groups[p.alert_group].append(p)
            alert_total += sum(1 for p in patients if p.alert_group is not None)
            wards.append({"code": code, "label": label, "patients": patients, "alert_groups": groups})
        return render(
            request,
            self.template_name,
            {
                "wards": wards,
                "ward_choices": HospitalWardChoices.choices,
                "selected_ward": selected,
                "admitted_total": len(admitted),
                "alert_total": alert_total,
            },
        )


class PatientSummaryView(LoginRequiredMixin, View):
    """
    One-screen clinical summary: identity, location, safety flags, and the latest data
    pulled together from every module that holds records for this patient.
    """

    template_name = "patients/patient_summary.html"

    def get(self, request, pk):
        if not can_access_clinical_phi(request.user):
            raise PermissionDenied("The clinical summary is restricted to clinical care staff.")
        patient = get_authorized_patient_or_404(request.user, pk)
        log_audit_event(
            action=AuditAction.VIEW,
            resource_type="PatientClinicalSummary",
            resource_id=str(patient.id),
            summary=f"Viewed one-screen clinical summary for {patient.full_name} ({patient.hospice_number})",
            user=request.user,
            request=request,
        )
        today = timezone.localdate()
        lookalikes = find_lookalikes(patient, user=request.user)
        active_episode = patient.episodes.filter(status="ACTIVE").first()
        encounters = patient.encounters.select_related("recorded_by").order_by("-encounter_date", "-created_at")
        symptoms = patient.symptom_records.order_by("-recorded_at")
        open_followups = [
            e
            for e in encounters[:20]
            if e.next_followup_date and e.next_followup_date >= today - datetime.timedelta(days=30)
        ]

        def _latest(qs, field):
            obj = qs.order_by(f"-{field}").first()
            return getattr(obj, field) if obj else None

        sources = [
            ("Encounters / visit notes", patient.encounters.count(), _latest(patient.encounters, "encounter_date")),
            ("Assessments", patient.assessments.count(), _latest(patient.assessments, "assessment_date")),
            (
                "Symptom (ESAS) records",
                patient.symptom_records.count(),
                _latest(patient.symptom_records, "recorded_at"),
            ),
            ("Medications", patient.medications.count(), _latest(patient.medications, "start_date")),
            ("Care plans", patient.care_plans.count(), _latest(patient.care_plans, "created_at")),
            ("Appointments", patient.appointments.count(), _latest(patient.appointments, "scheduled_date")),
            ("Documents", patient.documents.count(), _latest(patient.documents, "uploaded_at")),
            ("Communications", patient.communications.count(), _latest(patient.communications, "communication_date")),
            (
                "Referrals",
                patient.originating_referrals.count(),
                _latest(patient.originating_referrals, "referral_date"),
            ),
            ("Invoices", patient.invoices.count(), _latest(patient.invoices, "issue_date")),
        ]
        context = {
            "patient": patient,
            "lookalikes": lookalikes,
            "same_ward_lookalikes": [m for m in lookalikes if m.same_ward],
            "active_medications": patient.medications.filter(status="ACTIVE").order_by("medication_name"),
            "recent_encounters": encounters[:3],
            "latest_symptom": symptoms.first(),
            "active_care_plan": patient.care_plans.filter(status="ACTIVE").first(),
            "care_team": (
                active_episode.team_members.filter(end_date__isnull=True).select_related("staff_member__user")
                if active_episode
                else []
            ),
            "upcoming_appointments": patient.appointments.filter(
                status__in=["SCHEDULED", "CONFIRMED"], scheduled_date__gte=today
            )
            .select_related("staff_member__user")
            .order_by("scheduled_date", "scheduled_time")[:3],
            "open_followups": open_followups[:3],
            "sources": sources,
            "generated_at": timezone.now(),
        }
        return render(request, self.template_name, context)
