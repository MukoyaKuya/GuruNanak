from dataclasses import dataclass
from typing import Any

from django.db.models import Q, QuerySet

from apps.core.policies import can_access_clinical_phi

from .access import referral_queryset_for_user
from .models import Referral, ReferralStatusChoices


@dataclass(frozen=True)
class ReferralSearchFilter:
    query: str = ""
    status: str = ""
    priority: str = ""

    @classmethod
    def from_request(cls, request) -> "ReferralSearchFilter":
        return cls(
            query=request.GET.get("q", "").strip(),
            status=request.GET.get("status", "").strip(),
            priority=request.GET.get("priority", "").strip(),
        )

    def to_context(self) -> dict[str, Any]:
        return {
            "search_query": self.query,
            "selected_status": self.status,
            "selected_priority": self.priority,
        }


def get_all_referrals() -> QuerySet[Referral]:
    return Referral.objects.all().select_related("assigned_reviewer", "converted_patient").order_by("-referral_date")


def get_pending_referrals() -> QuerySet[Referral]:
    return (
        Referral.objects.filter(status__in=[ReferralStatusChoices.RECEIVED, ReferralStatusChoices.UNDER_REVIEW])
        .select_related("assigned_reviewer")
        .order_by("priority", "-referral_date")
    )


def filter_referrals(
    filter_obj: ReferralSearchFilter | None = None,
    *,
    query: str = "",
    status: str = "",
    priority: str = "",
    is_clinical: bool = True,
) -> QuerySet[Referral]:
    if filter_obj is not None:
        query = filter_obj.query or query
        status = filter_obj.status or status
        priority = filter_obj.priority or priority

    qs = Referral.objects.all().select_related("assigned_reviewer", "converted_patient").order_by("-referral_date")
    if query:
        q_filter = (
            Q(referral_number__icontains=query)
            | Q(patient_name__icontains=query)
            | Q(referring_facility__icontains=query)
        )
        if is_clinical:
            q_filter |= Q(primary_diagnosis__icontains=query)
        qs = qs.filter(q_filter)
    if status:
        qs = qs.filter(status=status)
    if priority:
        qs = qs.filter(priority=priority)
    return qs


def get_authorized_referrals_queryset(user, filters: ReferralSearchFilter | None = None) -> QuerySet[Referral]:
    clinical_access = can_access_clinical_phi(user)
    visible = referral_queryset_for_user(user)
    return filter_referrals(filter_obj=filters, is_clinical=clinical_access).filter(pk__in=visible.values("pk"))
