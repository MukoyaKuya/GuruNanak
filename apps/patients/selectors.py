from dataclasses import dataclass
from datetime import date
from typing import Any

from django.db.models import Exists, OuterRef, Q, QuerySet, Value
from django.db.models.functions import Concat

from .access import authorized_patient_queryset, can_access_clinical_phi, can_manage_all_patients
from .models import Patient, PatientStatusChoices


def get_patient_by_id(patient_id) -> Patient:
    return Patient.objects.prefetch_related("next_of_kin", "caregivers").get(id=patient_id)


def get_patient_by_hospice_number(hospice_number: str) -> Patient:
    return Patient.objects.prefetch_related("next_of_kin", "caregivers").get(hospice_number=hospice_number)


def get_active_patients() -> QuerySet[Patient]:
    return Patient.objects.filter(status=PatientStatusChoices.ACTIVE).order_by("-registration_date")


def _subtract_years(reference_date: date, years: int) -> date:
    """Subtract calendar years safely, clamping Feb 29 to Feb 28 in non-leap years."""
    try:
        return reference_date.replace(year=reference_date.year - years)
    except ValueError:
        return reference_date.replace(year=reference_date.year - years, month=2, day=28)


def search_patients(
    query: str = "",
    status: str = "",
    county: str = "",
    sex: str = "",
    date_from=None,
    date_to=None,
    year: str = "",
    age_group: str = "",
    is_clinical: bool = True,
) -> QuerySet[Patient]:
    qs = Patient.objects.annotate(
        full_name_annotated=Concat("first_name", Value(" "), "middle_name", Value(" "), "last_name"),
        first_middle_annotated=Concat("first_name", Value(" "), "middle_name"),
        first_last_annotated=Concat("first_name", Value(" "), "last_name"),
        middle_last_annotated=Concat("middle_name", Value(" "), "last_name"),
    ).order_by("-registration_date", "-created_at")

    if query:
        q = query.strip()
        tokens = q.split()

        # Token-based multi-field matching (matches every token in query against any name/field)
        token_filter = Q()
        for t in tokens:
            t_filter = (
                Q(first_name__icontains=t)
                | Q(middle_name__icontains=t)
                | Q(last_name__icontains=t)
                | Q(hospice_number__icontains=t)
                | Q(ip_op_number__icontains=t)
                | Q(daycare_number__icontains=t)
                | Q(phone_number__icontains=t)
                | Q(identification_number__icontains=t)
                | Q(address__icontains=t)
            )
            if is_clinical:
                t_filter |= Q(primary_diagnosis__icontains=t)
            token_filter &= t_filter

        named_filters = (
            token_filter
            | Q(full_name_annotated__icontains=q)
            | Q(first_middle_annotated__icontains=q)
            | Q(first_last_annotated__icontains=q)
            | Q(middle_last_annotated__icontains=q)
            | Q(hospice_number__icontains=q)
            | Q(ip_op_number__icontains=q)
            | Q(daycare_number__icontains=q)
        )
        if is_clinical:
            named_filters |= Q(primary_diagnosis__icontains=q)

        qs = qs.filter(named_filters)

    if status:
        qs = qs.filter(status=status)
    if county:
        qs = qs.filter(county__icontains=county)
    if sex:
        qs = qs.filter(sex=sex)
    if date_from:
        qs = qs.filter(registration_date__gte=date_from)
    if date_to:
        qs = qs.filter(registration_date__lte=date_to)
    if year:
        try:
            yr = int(year)
            qs = qs.filter(registration_date__year=yr)
        except (ValueError, TypeError):
            pass

    if age_group:
        today = date.today()
        if age_group == "pediatric":  # 0-17
            cutoff = _subtract_years(today, 18)
            qs = qs.filter(date_of_birth__gt=cutoff)
        elif age_group == "youth":  # 18-35
            max_cutoff = _subtract_years(today, 18)
            min_cutoff = _subtract_years(today, 36)
            qs = qs.filter(date_of_birth__lte=max_cutoff, date_of_birth__gt=min_cutoff)
        elif age_group == "adult":  # 36-59
            max_cutoff = _subtract_years(today, 36)
            min_cutoff = _subtract_years(today, 60)
            qs = qs.filter(date_of_birth__lte=max_cutoff, date_of_birth__gt=min_cutoff)
        elif age_group == "senior":  # 60+
            cutoff = _subtract_years(today, 60)
            qs = qs.filter(date_of_birth__lte=cutoff)

    return qs


@dataclass(frozen=True)
class PatientSearchFilter:
    query: str = ""
    status: str = ""
    county: str = ""
    sex: str = ""
    date_from: Any = None
    date_to: Any = None
    year: str = ""
    age_group: str = ""
    tab: str = ""

    @classmethod
    def from_request(cls, request) -> "PatientSearchFilter":
        user = request.user
        default_tab = (
            "caseload" if (getattr(user, "is_clinical", False) or getattr(user, "is_pharmacist", False)) else "master"
        )
        return cls(
            query=request.GET.get("q", "").strip(),
            status=request.GET.get("status", "").strip(),
            county=request.GET.get("county", "").strip(),
            sex=request.GET.get("sex", "").strip(),
            date_from=request.GET.get("date_from", "") or None,
            date_to=request.GET.get("date_to", "") or None,
            year=request.GET.get("year", "").strip(),
            age_group=request.GET.get("age_group", "").strip(),
            tab=request.GET.get("tab", default_tab),
        )

    def to_context(self) -> dict[str, Any]:
        return {
            "selected_tab": self.tab,
            "search_query": self.query,
            "selected_status": self.status,
            "selected_county": self.county,
            "selected_sex": self.sex,
            "selected_date_from": self.date_from or "",
            "selected_date_to": self.date_to or "",
            "selected_year": self.year,
            "selected_age_group": self.age_group,
        }


def get_patient_directory_queryset(user, filters: PatientSearchFilter | None = None) -> QuerySet[Patient]:
    """
    Returns the filtered queryset for the patient directory views based on user role and search filters.
    """
    if filters is None:
        filters = PatientSearchFilter()

    clinical_search = can_access_clinical_phi(user)

    from apps.operations.models import DeletionRequestStatusChoices, PatientDeletionRequest

    queryset = search_patients(
        query=filters.query,
        status=filters.status,
        county=filters.county,
        sex=filters.sex,
        date_from=filters.date_from,
        date_to=filters.date_to,
        year=filters.year,
        age_group=filters.age_group,
        is_clinical=clinical_search,
    ).annotate(
        has_pending_deletion=Exists(
            PatientDeletionRequest.objects.filter(
                patient=OuterRef("pk"),
                status=DeletionRequestStatusChoices.PENDING,
            )
        )
    )

    is_manager = can_manage_all_patients(user)

    # Receptionists cannot see patients once Operations has confirmed/archived them (CLOSED).
    if getattr(user, "is_receptionist", False) and not is_manager:
        return queryset.exclude(status=PatientStatusChoices.CLOSED)

    # Operations Managers & Administrators keep and can view all records (including CLOSED/archived).
    if is_manager:
        if filters.tab == "caseload":
            return queryset.filter(status=PatientStatusChoices.ACTIVE)
        return queryset

    # Hide archived/closed records from default clinical views unless explicitly filtered by status.
    if not filters.status:
        queryset = queryset.exclude(status=PatientStatusChoices.CLOSED)

    # Clinical and pharmacy staff must remain within their assigned patient scope,
    # even if they manually request the operational master-registry tab.
    if getattr(user, "is_clinical", False) or getattr(user, "is_pharmacist", False):
        return queryset.filter(pk__in=authorized_patient_queryset(user).values("pk"))

    return queryset.none()
