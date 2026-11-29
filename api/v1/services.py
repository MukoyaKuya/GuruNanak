"""Transactional API adapters for the domain mutation services."""

from typing import Any

from django.db import transaction

from apps.appointments.services import schedule_appointment, update_appointment_status
from apps.assessments.services import record_assessment
from apps.audit.models import AuditAction
from apps.audit.services import log_audit_event
from apps.care.models import CarePlan, CarePlanStatusChoices
from apps.care.services import create_care_plan
from apps.encounters.services import record_encounter
from apps.medications.services import prescribe_medication, update_medication_status
from apps.patients.services import register_patient, update_patient_demographics
from apps.referrals.services import create_referral
from apps.symptoms.services import record_esas_assessment


def _take(data, names):
    return {name: data.pop(name) for name in names.split() if name in data}


@transaction.atomic
def create_api_record(*, model, data, user):
    data = dict(data)
    name = model.__name__
    instance: Any
    if name == "Patient":
        extra = _take(data, "blood_group registration_date status")
        instance = register_patient(created_by=user, **data)
        data = extra
    elif name == "Referral":
        for field in ("referring_facility", "primary_diagnosis", "reason_for_referral"):
            data.setdefault(field, "")
        instance = create_referral(created_by=user, **data)
        data = {}
    elif name == "CarePlan":
        instance = create_care_plan(user=user, **data)
        data = {}
    elif name == "Encounter":
        data.setdefault("encounter_type", model._meta.get_field("encounter_type").get_default())
        extra = _take(data, "episode encounter_date")
        instance = record_encounter(user=user, **data)
        data = extra
    elif name == "Assessment":
        data.setdefault("assessment_type", model._meta.get_field("assessment_type").get_default())
        extra = _take(data, "assessment_date")
        instance = record_assessment(user=user, **data)
        data = extra
    elif name == "SymptomAssessmentRecord":
        extra = _take(data, "recorded_at")
        instance = record_esas_assessment(user=user, symptom_scores={}, **data)
        data = extra
    elif name == "MedicationStatement":
        extra = _take(data, "status end_date")
        instance = prescribe_medication(user=user, **data)
        if "status" in extra:
            update_medication_status(medication=instance, status=extra.pop("status"), user=user)
        data = extra
    elif name == "Appointment":
        data.setdefault("appointment_type", model._meta.get_field("appointment_type").get_default())
        extra = _take(data, "status outcome_notes")
        instance = schedule_appointment(user=user, **data)
        if extra:
            update_appointment_status(
                appointment=instance, status=extra.pop("status", instance.status), user=user, **extra
            )
        data = {}
    else:
        raise ValueError(f"No API creation service for {name}")
    for field, value in data.items():
        setattr(instance, field, value)
    if data:
        instance.save()
    # DateField defaults using timezone.now are datetimes until read back.
    instance.refresh_from_db()
    return instance


@transaction.atomic
def update_api_record(*, instance, data, user):
    # Serialize updates to the same record and audit the committed mutation.
    instance = type(instance).objects.select_for_update().get(pk=instance.pk)
    if isinstance(instance, CarePlan) and data.get("status") == CarePlanStatusChoices.ACTIVE:
        CarePlan.objects.filter(patient=instance.patient, status=CarePlanStatusChoices.ACTIVE).exclude(
            pk=instance.pk
        ).update(status=CarePlanStatusChoices.COMPLETED)
    for field, value in data.items():
        setattr(instance, field, value)
    instance.full_clean()
    name = type(instance).__name__
    if name == "Patient":
        return update_patient_demographics(patient=instance, user=user, **data)
    if name == "Appointment" and "status" in data:
        return update_appointment_status(appointment=instance, status=instance.status, user=user)
    if name == "MedicationStatement" and "status" in data:
        return update_medication_status(medication=instance, status=instance.status, user=user)
    instance.save()
    log_audit_event(
        action=AuditAction.UPDATE,
        resource_type=name,
        resource_id=str(instance.pk),
        summary=f"Updated {name} via API",
        user=user,
        metadata={"fields": sorted(data)},
    )
    return instance
