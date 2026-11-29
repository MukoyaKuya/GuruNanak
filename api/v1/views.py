from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets

from apps.accounts.permissions import (
    IsAppointmentApiPermission,
    IsAuthenticatedApiPermission,
    IsClinicalOrManagerPermission,
    IsClinicalStaffPermission,
    IsPharmacistOrClinicalPermission,
)
from apps.appointments.models import Appointment
from apps.assessments.models import Assessment
from apps.care.models import CarePlan
from apps.core.policies import can_access_clinical_phi
from apps.encounters.models import Encounter
from apps.medications.models import MedicationStatement
from apps.patients.access import authorized_patient_queryset, can_manage_all_patients
from apps.patients.models import Patient, PatientStatusChoices
from apps.referrals.access import referral_queryset_for_user
from apps.referrals.models import Referral
from apps.symptoms.models import SymptomAssessmentRecord

from .serializers import (
    AppointmentSerializer,
    AppointmentSummarySerializer,
    AssessmentSerializer,
    CarePlanSerializer,
    EncounterSerializer,
    MedicationStatementSerializer,
    PatientSerializer,
    PatientSummarySerializer,
    ReferralSerializer,
    ReferralSummarySerializer,
    SymptomRecordSerializer,
)
from .services import create_api_record, update_api_record


class NonDestructiveModelViewSet(viewsets.ModelViewSet):
    """Expose API writes without allowing unaudited hard deletes."""

    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def perform_create(self, serializer):
        serializer.instance = create_api_record(
            model=serializer.Meta.model, data=serializer.validated_data, user=self.request.user
        )

    def perform_update(self, serializer):
        serializer.instance = update_api_record(
            instance=serializer.instance, data=serializer.validated_data, user=self.request.user
        )


class PatientViewSet(NonDestructiveModelViewSet):
    queryset = Patient.objects.all().prefetch_related("next_of_kin", "caregivers").order_by("-registration_date")
    permission_classes = [IsAuthenticatedApiPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "sex", "county"]
    search_fields = [
        "hospice_number",
        "first_name",
        "last_name",
        "phone_number",
        "identification_number",
        "primary_diagnosis",
    ]
    ordering_fields = ["registration_date", "last_name", "hospice_number"]

    def get_queryset(self):
        user = self.request.user
        if can_manage_all_patients(user):
            return self.queryset
        if user.is_receptionist:
            return self.queryset.exclude(status=PatientStatusChoices.CLOSED)
        if user.is_clinical or getattr(user, "is_pharmacist", False):
            return self.queryset.filter(pk__in=authorized_patient_queryset(user).values("pk"))
        return self.queryset.none()

    def get_serializer_class(self):
        if can_access_clinical_phi(self.request.user):
            return PatientSerializer
        return PatientSummarySerializer

    def filter_queryset(self, queryset):
        if not can_access_clinical_phi(self.request.user):
            self.search_fields = ["hospice_number", "first_name", "last_name", "phone_number", "identification_number"]
        else:
            self.search_fields = [
                "hospice_number",
                "first_name",
                "last_name",
                "phone_number",
                "identification_number",
                "primary_diagnosis",
            ]
        return super().filter_queryset(queryset)


class ReferralViewSet(NonDestructiveModelViewSet):
    queryset = Referral.objects.all().order_by("-referral_date")
    permission_classes = [IsClinicalOrManagerPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["status", "priority", "referral_source"]
    search_fields = ["referral_number", "patient_name", "referring_facility", "primary_diagnosis"]

    def get_queryset(self):
        return self.queryset.filter(pk__in=referral_queryset_for_user(self.request.user).values("pk"))

    def get_serializer_class(self):
        if can_access_clinical_phi(self.request.user):
            return ReferralSerializer
        return ReferralSummarySerializer

    def filter_queryset(self, queryset):
        if can_access_clinical_phi(self.request.user):
            self.search_fields = ["referral_number", "patient_name", "referring_facility", "primary_diagnosis"]
        else:
            self.search_fields = ["referral_number", "patient_name", "referring_facility"]
        return super().filter_queryset(queryset)


class CarePlanViewSet(NonDestructiveModelViewSet):
    queryset = CarePlan.objects.all().prefetch_related("needs").order_by("-created_at")
    serializer_class = CarePlanSerializer
    permission_classes = [IsClinicalStaffPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["patient", "status"]
    search_fields = ["title", "primary_diagnosis", "overall_goals"]

    def get_queryset(self):
        return super().get_queryset().filter(patient__in=authorized_patient_queryset(self.request.user))


class EncounterViewSet(NonDestructiveModelViewSet):
    queryset = Encounter.objects.all().select_related("patient", "recorded_by").order_by("-encounter_date")
    serializer_class = EncounterSerializer
    permission_classes = [IsClinicalStaffPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["patient", "encounter_type", "encounter_date"]
    search_fields = ["reason", "clinical_notes", "interventions_performed"]

    def get_queryset(self):
        return super().get_queryset().filter(patient__in=authorized_patient_queryset(self.request.user))


class AssessmentViewSet(NonDestructiveModelViewSet):
    queryset = Assessment.objects.all().select_related("patient", "assessor").order_by("-assessment_date")
    serializer_class = AssessmentSerializer
    permission_classes = [IsClinicalStaffPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["patient", "assessment_type", "assessment_date"]
    search_fields = ["clinical_summary"]

    def get_queryset(self):
        return super().get_queryset().filter(patient__in=authorized_patient_queryset(self.request.user))


class SymptomRecordViewSet(NonDestructiveModelViewSet):
    queryset = (
        SymptomAssessmentRecord.objects.all()
        .prefetch_related("scores")
        .select_related("patient", "recorded_by")
        .order_by("-recorded_at")
    )
    serializer_class = SymptomRecordSerializer
    permission_classes = [IsClinicalStaffPermission]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["patient"]

    def get_queryset(self):
        return super().get_queryset().filter(patient__in=authorized_patient_queryset(self.request.user))


class MedicationStatementViewSet(NonDestructiveModelViewSet):
    queryset = MedicationStatement.objects.all().select_related("patient").order_by("-start_date")
    serializer_class = MedicationStatementSerializer
    permission_classes = [IsPharmacistOrClinicalPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["patient", "status", "route"]
    search_fields = ["medication_name", "indication"]

    def get_queryset(self):
        return super().get_queryset().filter(patient__in=authorized_patient_queryset(self.request.user))


class AppointmentViewSet(NonDestructiveModelViewSet):
    queryset = (
        Appointment.objects.all()
        .select_related("patient", "staff_member__user")
        .order_by("scheduled_date", "scheduled_time")
    )
    serializer_class = AppointmentSerializer
    permission_classes = [IsAppointmentApiPermission]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["patient", "staff_member", "status", "appointment_type", "scheduled_date"]
    search_fields = ["location", "patient__first_name", "patient__last_name", "patient__hospice_number"]

    def filter_queryset(self, queryset):
        user = self.request.user
        if can_access_clinical_phi(user):
            self.search_fields = [
                "reason",
                "notes",
                "location",
                "patient__first_name",
                "patient__last_name",
                "patient__hospice_number",
            ]
        else:
            self.search_fields = ["location", "patient__first_name", "patient__last_name", "patient__hospice_number"]
        return super().filter_queryset(queryset)

    def get_serializer_class(self):
        user = self.request.user
        if can_access_clinical_phi(user):
            return AppointmentSerializer
        return AppointmentSummarySerializer

    def get_queryset(self):
        from apps.patients.access import authorized_appointment_queryset

        return self.queryset.filter(pk__in=authorized_appointment_queryset(self.request.user).values("pk"))
