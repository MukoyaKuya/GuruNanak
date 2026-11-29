from functools import wraps
from typing import Any

from django.contrib.auth.mixins import UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from rest_framework import permissions

from apps.core.policies import (
    MEDICATION_RECORDER_ROLES,
    PRESCRIBER_ROLES,
    _has_role,
    can_access_clinical_phi,
    can_prescribe,
    can_record_medications,
    can_schedule_appointments,
)

from .models import RoleChoices

__all__ = [
    "PRESCRIBER_ROLES",
    "MEDICATION_RECORDER_ROLES",
    "_has_role",
    "can_prescribe",
    "can_record_medications",
    "role_required",
    "RoleRequiredMixin",
    "ClinicalStaffRequiredMixin",
    "DoctorRequiredMixin",
    "NurseRequiredMixin",
    "ManagerRequiredMixin",
    "IsClinicalStaffPermission",
    "IsClinicalOrManagerPermission",
    "IsPharmacistOrClinicalPermission",
    "IsManagerOrAdminPermission",
    "IsAuthenticatedApiPermission",
    "IsAppointmentApiPermission",
]


def role_required(*allowed_roles):
    """
    Decorator for views requiring one of the allowed roles.
    Superusers and System Administrators always have administrative bypass.
    """

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("accounts:login")
            if request.user.is_superuser or request.user.role == RoleChoices.ADMINISTRATOR:
                return view_func(request, *args, **kwargs)
            if request.user.role in allowed_roles:
                return view_func(request, *args, **kwargs)
            raise PermissionDenied("You do not have permission to perform this clinical or administrative action.")

        return _wrapped_view

    return decorator


class RoleRequiredMixin(UserPassesTestMixin):
    """
    CBV mixin to restrict access based on user role.
    """

    request: Any
    allowed_roles: list[Any] = []

    def test_func(self):
        user = self.request.user
        if not user.is_authenticated:
            return False
        if user.is_superuser or user.role == RoleChoices.ADMINISTRATOR:
            return True
        return user.role in self.allowed_roles


class ClinicalStaffRequiredMixin(RoleRequiredMixin):
    allowed_roles = [
        RoleChoices.DOCTOR,
        RoleChoices.NURSE,
        RoleChoices.CLINICAL_OFFICER,
        RoleChoices.SOCIAL_WORKER,
        RoleChoices.COUNSELLOR,
    ]


class DoctorRequiredMixin(RoleRequiredMixin):
    allowed_roles = [RoleChoices.DOCTOR]


class NurseRequiredMixin(RoleRequiredMixin):
    allowed_roles = [RoleChoices.NURSE, RoleChoices.DOCTOR, RoleChoices.CLINICAL_OFFICER]


class ManagerRequiredMixin(RoleRequiredMixin):
    allowed_roles = [RoleChoices.MANAGER, RoleChoices.ADMINISTRATOR]


# DRF Permissions
class IsClinicalStaffPermission(permissions.BasePermission):
    """Restricts access to clinical staff members (Doctor, Nurse, CO, Social Worker, Counsellor) and Administrators."""

    def has_permission(self, request, view):
        return can_access_clinical_phi(request.user)


class IsClinicalOrManagerPermission(permissions.BasePermission):
    """Allows clinical referral access and operations-safe manager access."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_clinical or user.is_manager or user.is_superuser))


class IsPharmacistOrClinicalPermission(permissions.BasePermission):
    """Medication reads for clinical staff and pharmacists; writes follow the shared medication-recording policy."""

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return bool(can_access_clinical_phi(request.user) or getattr(request.user, "is_pharmacist", False))
        return can_record_medications(request.user)


class IsManagerOrAdminPermission(permissions.BasePermission):
    """Restricts management / export access to Managers and System Administrators."""

    def has_permission(self, request, view):
        return bool(
            request.user and request.user.is_authenticated and (request.user.is_manager or request.user.is_superuser)
        )


class IsAuthenticatedApiPermission(permissions.BasePermission):
    """Allow reads to authenticated staff and limit API writes to explicit roles."""

    write_roles = {
        RoleChoices.DOCTOR,
        RoleChoices.NURSE,
        RoleChoices.CLINICAL_OFFICER,
        RoleChoices.SOCIAL_WORKER,
        RoleChoices.COUNSELLOR,
        RoleChoices.MANAGER,
        RoleChoices.ADMINISTRATOR,
    }

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        if user.is_superuser or user.role == RoleChoices.ADMINISTRATOR:
            return True
        return user.role in self.write_roles


class IsAppointmentApiPermission(IsAuthenticatedApiPermission):
    """Allow appointment reads broadly, but reserve API writes for scheduling roles."""

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return super().has_permission(request, view)
        return can_schedule_appointments(request.user)
