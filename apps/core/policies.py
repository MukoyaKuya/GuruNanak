"""Canonical RBAC access policies and role predicates for Guru Nanak Hospital PCMS.

This module is the single source of truth for authorization checks across all domain apps,
ensuring consistent enforcement across web views, API endpoints, templates, and background tasks.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from apps.accounts.models import RoleChoices

# Roles that may issue clinical instructions / prescriptions sensu strictu.
PRESCRIBER_ROLES = {RoleChoices.DOCTOR, RoleChoices.CLINICAL_OFFICER}

# Roles that may create or update medication statements: prescribers plus nurses.
MEDICATION_RECORDER_ROLES = PRESCRIBER_ROLES | {RoleChoices.NURSE}

# Roles eligible for clinical data access and clinical care delivery.
CLINICAL_ROLES = {
    RoleChoices.DOCTOR,
    RoleChoices.NURSE,
    RoleChoices.CLINICAL_OFFICER,
    RoleChoices.SOCIAL_WORKER,
    RoleChoices.COUNSELLOR,
}

# Roles with scheduling privileges.
SCHEDULING_ROLES = {
    RoleChoices.RECEPTIONIST,
    RoleChoices.MANAGER,
    RoleChoices.ADMINISTRATOR,
}


def _has_role(user: Any, roles: Collection[str]) -> bool:
    """Helper verifying user authentication and checking against authorized roles or superuser status."""
    if not (user and getattr(user, "is_authenticated", False)):
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "role", "") == RoleChoices.ADMINISTRATOR:
        return True
    return getattr(user, "role", "") in roles


def can_manage_all_patients(user: Any) -> bool:
    """True for system administrators and operations managers."""
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and (
            getattr(user, "is_superuser", False)
            or getattr(user, "role", "") in (RoleChoices.ADMINISTRATOR, RoleChoices.MANAGER)
        )
    )


def is_operations_manager(user: Any) -> bool:
    """True specifically for non-superuser Operations Managers without clinical role."""
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and getattr(user, "role", "") == RoleChoices.MANAGER
        and not getattr(user, "is_superuser", False)
        and getattr(user, "role", "") != RoleChoices.ADMINISTRATOR
    )


def can_access_clinical_phi(user: Any) -> bool:
    """
    Returns True for clinical staff (Doctors, Nurses, Clinical Officers, etc.) and System Administrators.
    Operations Managers, Pharmacists, and Receptionists are non-clinical and must NOT view sensitive clinical diagnoses.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "role", "") == RoleChoices.ADMINISTRATOR:
        return True
    if (
        getattr(user, "is_receptionist", False)
        or getattr(user, "role", "") == RoleChoices.MANAGER
        or getattr(user, "role", "") == RoleChoices.PHARMACIST
    ):
        return False
    return bool(getattr(user, "is_clinical", False) or getattr(user, "role", "") in CLINICAL_ROLES)


def can_schedule_appointments(user: Any) -> bool:
    """
    Returns True for Receptionists, Clinical Staff, and Administrators.
    Operations Managers cannot book appointments unless granted administrative bypass.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "role", "") == RoleChoices.ADMINISTRATOR:
        return True
    if getattr(user, "role", "") == RoleChoices.MANAGER or getattr(user, "role", "") == RoleChoices.PHARMACIST:
        return False
    return bool(getattr(user, "is_receptionist", False) or getattr(user, "is_clinical", False))


def can_register_patients(user: Any) -> bool:
    """
    Returns True for Front Desk Receptionists and System Administrators.
    Operations Managers and Pharmacists cannot register patients directly.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False) or getattr(user, "role", "") == RoleChoices.ADMINISTRATOR:
        return True
    if getattr(user, "role", "") == RoleChoices.MANAGER or getattr(user, "role", "") == RoleChoices.PHARMACIST:
        return False
    return bool(getattr(user, "is_receptionist", False))


def can_conduct_clinical_encounters(user: Any) -> bool:
    """
    Returns True for clinical practitioners.
    Operations Managers, Receptionists, and Pharmacists cannot conduct clinical encounters.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if (
        getattr(user, "role", "") == RoleChoices.MANAGER
        or getattr(user, "is_receptionist", False)
        or getattr(user, "role", "") == RoleChoices.PHARMACIST
    ):
        return False
    return bool(
        getattr(user, "is_clinical", False)
        or getattr(user, "is_superuser", False)
        or getattr(user, "role", "") == RoleChoices.ADMINISTRATOR
    )


def can_prescribe(user: Any) -> bool:
    """Doctors and Clinical Officers may issue prescriptions."""
    return _has_role(user, PRESCRIBER_ROLES)


def can_record_medications(user: Any) -> bool:
    """Prescribers and nurses may record or update medication statements."""
    return _has_role(user, MEDICATION_RECORDER_ROLES)


def can_review_referrals(user: Any) -> bool:
    """Clinical staff, Managers, and Administrators may review intake referrals."""
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and (
            getattr(user, "is_superuser", False)
            or getattr(user, "role", "") in (RoleChoices.ADMINISTRATOR, RoleChoices.MANAGER)
            or getattr(user, "is_clinical", False)
        )
    )
