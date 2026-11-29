from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.patients.access import authorized_appointment_queryset, can_access_clinical_phi
from apps.patients.models import Patient

from .models import Appointment, AppointmentStatusChoices, AppointmentTypeChoices


@dataclass(frozen=True)
class AppointmentSearchFilter:
    query: str = ""
    status: str = ""
    staff_id: str = ""
    appointment_type: str = ""
    date_from: str | None = None
    date_to: str | None = None

    @classmethod
    def from_request(cls, request) -> "AppointmentSearchFilter":
        return cls(
            query=request.GET.get("q", "").strip(),
            status=request.GET.get("status", "").strip(),
            staff_id=request.GET.get("staff_id", "").strip(),
            appointment_type=request.GET.get("type", "").strip(),
            date_from=request.GET.get("date_from", "") or None,
            date_to=request.GET.get("date_to", "") or None,
        )

    def to_context(self) -> dict[str, Any]:
        return {
            "search_query": self.query,
            "selected_status": self.status,
            "selected_staff": self.staff_id,
            "selected_type": self.appointment_type,
            "selected_date_from": self.date_from or "",
            "selected_date_to": self.date_to or "",
        }


def get_daily_appointments(target_date: date | None = None) -> QuerySet[Appointment]:
    d = target_date or timezone.localdate()
    return (
        Appointment.objects.filter(scheduled_date=d)
        .select_related("patient", "staff_member__user")
        .order_by("scheduled_time")
    )


def get_upcoming_appointments(
    start_date: date | None = None,
    limit: int = 50,
    queryset: QuerySet[Appointment] | None = None,
) -> QuerySet[Appointment]:
    today = start_date or timezone.localdate()
    now_time = timezone.localtime(timezone.now()).time()
    base_queryset = queryset if queryset is not None else Appointment.objects.all()
    return (
        base_queryset.exclude(status=AppointmentStatusChoices.COMPLETED)
        .filter(Q(scheduled_date__gt=today) | Q(scheduled_date=today, scheduled_time__gte=now_time))
        .select_related("patient", "staff_member__user")
        .order_by("scheduled_date", "scheduled_time")[:limit]
    )


def get_weekly_appointments(start_date: date | None = None) -> QuerySet[Appointment]:
    today = start_date or timezone.localdate()
    now_time = timezone.localtime(timezone.now()).time()
    e = today + timedelta(days=7)
    return (
        Appointment.objects.exclude(status=AppointmentStatusChoices.COMPLETED)
        .filter(
            Q(scheduled_date__gt=today, scheduled_date__lte=e) | Q(scheduled_date=today, scheduled_time__gte=now_time)
        )
        .select_related("patient", "staff_member__user")
        .order_by("scheduled_date", "scheduled_time")
    )


def search_appointments(
    filter_obj: AppointmentSearchFilter | None = None,
    *,
    query: str | None = None,
    status: str | None = None,
    staff_id: str | None = None,
    appointment_type: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    is_clinical: bool = True,
) -> QuerySet[Appointment]:
    if filter_obj is not None:
        query = filter_obj.query or query
        status = filter_obj.status or status
        staff_id = filter_obj.staff_id or staff_id
        appointment_type = filter_obj.appointment_type or appointment_type
        date_from = filter_obj.date_from or date_from
        date_to = filter_obj.date_to or date_to

    qs = Appointment.objects.select_related("patient", "staff_member__user").order_by(
        "-scheduled_date", "-scheduled_time"
    )

    if query:
        q_clean = query.strip()
        q_filter = (
            Q(patient__first_name__icontains=q_clean)
            | Q(patient__last_name__icontains=q_clean)
            | Q(patient__hospice_number__icontains=q_clean)
            | Q(location__icontains=q_clean)
        )
        if is_clinical:
            q_filter |= Q(reason__icontains=q_clean)
        qs = qs.filter(q_filter)

    if status and status in AppointmentStatusChoices.values:
        qs = qs.filter(status=status)

    if staff_id:
        qs = qs.filter(staff_member__id=staff_id)

    if appointment_type and appointment_type in AppointmentTypeChoices.values:
        qs = qs.filter(appointment_type=appointment_type)

    if date_from:
        qs = qs.filter(scheduled_date__gte=date_from)

    if date_to:
        qs = qs.filter(scheduled_date__lte=date_to)

    return qs


def get_authorized_appointments_queryset(user, filters: AppointmentSearchFilter | None = None) -> QuerySet[Appointment]:
    visible = authorized_appointment_queryset(user)
    clinical_search = can_access_clinical_phi(user)
    return search_appointments(filter_obj=filters, is_clinical=clinical_search).filter(pk__in=visible.values("pk"))


def group_upcoming_appointments(
    upcoming: QuerySet[Appointment] | list[Appointment], today: date
) -> list[dict[str, Any]]:
    grouped_dict: defaultdict[date, list[Appointment]] = defaultdict(list)
    for appt in upcoming:
        grouped_dict[appt.scheduled_date].append(appt)

    from datetime import time

    grouped_upcoming = []
    for d in sorted(grouped_dict.keys()):
        grouped_upcoming.append(
            {
                "date": d,
                "is_today": (d == today),
                "is_tomorrow": (d == today + timedelta(days=1)),
                "appointments": sorted(grouped_dict[d], key=lambda a: a.scheduled_time or time.min),
            }
        )
    return grouped_upcoming


def get_patient_appointments(patient: Patient) -> QuerySet[Appointment]:
    return (
        Appointment.objects.filter(patient=patient)
        .select_related("staff_member__user")
        .order_by("-scheduled_date", "-scheduled_time")
    )
