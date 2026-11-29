from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import RoleChoices
from apps.accounts.services import create_staff_user
from apps.audit.models import AuditAction, AuditEvent
from apps.care.models import CarePlan
from apps.patients.models import Patient
from apps.patients.services import register_patient


@pytest.fixture
def doctor():
    return create_staff_user(
        email="api-services@example.com",
        username="api_services",
        first_name="API",
        last_name="Doctor",
        password="test-password",
        role=RoleChoices.DOCTOR,
    )


@pytest.fixture
def client(doctor):
    client = APIClient()
    client.force_authenticate(doctor)
    return client


@pytest.fixture
def patient(doctor):
    return register_patient(first_name="API", last_name="Patient", created_by=doctor)


@pytest.mark.django_db
def test_patient_api_runs_registration_and_commit_notifications(client, doctor, django_capture_on_commit_callbacks):
    with patch("apps.patients.services.notify_clinical_team_of_new_patient") as notify:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post("/api/v1/patients/", {"first_name": "New", "last_name": "Patient"})
            assert response.status_code == 201, response.data
            assert not notify.called
        patient = Patient.objects.get(pk=response.data["id"])
        assert patient.episodes.filter(status="ACTIVE").exists()
        assert AuditEvent.objects.filter(resource_id=str(patient.pk), action=AuditAction.CREATE, user=doctor).exists()
        notify.assert_called_once_with(patient=patient, registered_by=doctor)


@pytest.mark.django_db
def test_duplicate_api_registration_is_validation_error(client, patient):
    payload = {"first_name": "Duplicate", "last_name": "Patient", "identification_number": "12345678"}
    assert client.post("/api/v1/patients/", payload).status_code == 201
    before = Patient.objects.count()
    response = client.post("/api/v1/patients/", payload)
    assert response.status_code == 400
    assert Patient.objects.count() == before


@pytest.mark.django_db
@pytest.mark.parametrize(
    "endpoint,payload,resource",
    [
        ("care-plans", {"overall_goals": "Comfort"}, "CarePlan"),
        ("encounters", {"reason": "Review", "clinical_notes": "Comfort maintained"}, "Encounter"),
        ("assessments", {"assessment_type": "INITIAL", "clinical_summary": "Initial review"}, "Assessment"),
        ("symptoms", {"clinical_notes": "Comfort maintained"}, "SymptomRecord"),
        ("medications", {"medication_name": "Paracetamol", "dosage": "500mg", "frequency": "Daily"}, "Medication"),
    ],
)
def test_clinical_api_creates_are_audited(client, patient, doctor, endpoint, payload, resource):
    response = client.post(f"/api/v1/{endpoint}/", {"patient": str(patient.pk), **payload}, format="json")
    assert response.status_code == 201, response.data
    assert AuditEvent.objects.filter(resource_type=resource, resource_id=response.data["id"], user=doctor).exists()
    if endpoint == "medications":
        assert response.data["prescriber_name"] == doctor.display_name
    updates = {
        "care-plans": {"overall_goals": "Updated goals"},
        "encounters": {"clinical_notes": "Updated notes"},
        "assessments": {"clinical_summary": "Updated summary"},
        "symptoms": {"clinical_notes": "Updated notes"},
        "medications": {"dosage": "250mg"},
    }
    response = client.patch(f"/api/v1/{endpoint}/{response.data['id']}/", updates[endpoint], format="json")
    assert response.status_code == 200, response.data
    assert AuditEvent.objects.filter(resource_id=response.data["id"], action=AuditAction.UPDATE, user=doctor).exists()


@pytest.mark.django_db
def test_referral_api_create_and_update_are_audited(client, doctor):
    response = client.post(
        "/api/v1/referrals/",
        {
            "patient_name": "Referral Patient",
            "referring_facility": "Clinic",
            "reason_for_referral": "Symptom management",
            "primary_diagnosis": "Diagnosis",
        },
    )
    assert response.status_code == 201, response.data
    assert response.data["referral_number"].startswith("REF-")
    record_id = response.data["id"]
    assert AuditEvent.objects.filter(resource_id=record_id, action=AuditAction.CREATE, user=doctor).exists()
    response = client.patch(f"/api/v1/referrals/{record_id}/", {"priority": "URGENT"}, format="json")
    assert response.status_code == 200, response.data
    assert AuditEvent.objects.filter(resource_id=record_id, action=AuditAction.UPDATE, user=doctor).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "endpoint,payload",
    [
        ("care-plans", {"overall_goals": "Comfort"}),
        ("encounters", {"reason": "Review", "clinical_notes": "Comfort maintained"}),
    ],
)
def test_episode_must_match_patient_on_create_and_patch(client, patient, doctor, endpoint, payload):
    other = register_patient(first_name="Other", last_name="Patient", created_by=doctor)
    episode = other.episodes.first()
    response = client.post(
        f"/api/v1/{endpoint}/",
        {
            "patient": str(patient.pk),
            "episode": str(episode.pk),
            **payload,
        },
        format="json",
    )
    assert response.status_code == 400
    assert "episode" in response.data
    response = client.post(f"/api/v1/{endpoint}/", {"patient": str(patient.pk), **payload}, format="json")
    assert response.status_code == 201, response.data
    detail = f"/api/v1/{endpoint}/{response.data['id']}/"
    response = client.patch(detail, {"episode": str(episode.pk)}, format="json")
    assert response.status_code == 400
    response = client.patch(detail, payload, format="json")
    assert response.status_code == 200, response.data
    assert AuditEvent.objects.filter(resource_id=response.data["id"], action=AuditAction.UPDATE).exists()


@pytest.mark.django_db
def test_new_active_care_plan_completes_previous_plan(client, patient):
    payload = {"patient": str(patient.pk), "overall_goals": "Comfort", "status": "ACTIVE"}
    first = client.post("/api/v1/care-plans/", payload)
    second = client.post("/api/v1/care-plans/", payload)
    assert first.status_code == second.status_code == 201
    assert CarePlan.objects.get(pk=first.data["id"]).status == "COMPLETED"


@pytest.mark.django_db
def test_appointment_api_notifies_and_rejects_future_completion(
    client,
    patient,
    doctor,
    django_capture_on_commit_callbacks,
):
    payload = {
        "patient": str(patient.pk),
        "staff_member": str(doctor.staff_profile.pk),
        "appointment_type": "CLINIC_VISIT",
        "scheduled_date": str(timezone.localdate() + timedelta(days=2)),
        "reason": "Review",
    }
    with patch("apps.appointments.services.notify_staff_of_new_appointment") as notify:
        with django_capture_on_commit_callbacks(execute=True):
            response = client.post("/api/v1/appointments/", payload)
            assert response.status_code == 201, response.data
        notify.assert_called_once()
    detail = f"/api/v1/appointments/{response.data['id']}/"
    response = client.patch(detail, {"status": "COMPLETED"}, format="json")
    assert response.status_code == 400
    response = client.get(detail)
    assert response.data["status"] == "SCHEDULED"


@pytest.mark.django_db
def test_api_mutation_rolls_back_when_audit_write_fails(client, patient):
    before = patient.encounters.count()
    with patch("apps.encounters.services.log_audit_event", side_effect=RuntimeError("audit unavailable")):
        response = client.post(
            "/api/v1/encounters/",
            {
                "patient": str(patient.pk),
                "reason": "Review",
                "clinical_notes": "Notes",
            },
        )
    assert response.status_code == 500
    assert patient.encounters.count() == before


@pytest.mark.django_db
@pytest.mark.parametrize("operation", ["update", "delete"])
def test_audit_queryset_mutations_are_blocked(patient, operation):
    events = AuditEvent.objects.filter(resource_id=str(patient.pk))
    with pytest.raises(RuntimeError, match="immutable"):
        if operation == "update":
            events.update(summary="Tampered")
        else:
            events.delete()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_auditevent SET summary = 'Tampered' WHERE id = %s",
        "DELETE FROM audit_auditevent WHERE id = %s",
    ],
)
def test_database_blocks_direct_audit_mutations(patient, sql):
    event = AuditEvent.objects.filter(resource_id=str(patient.pk)).first()
    original = event.summary
    pk = str(event.pk) if connection.features.has_native_uuid_field else event.pk.hex
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, [pk])
    event.refresh_from_db()
    assert event.summary == original


@pytest.mark.django_db(transaction=True)
def test_audit_trigger_migration_round_trip():
    try:
        call_command("migrate", "audit", "0002", verbosity=0)
        call_command("migrate", "audit", "0003", verbosity=0)
        event = AuditEvent.objects.create(action=AuditAction.VIEW, resource_type="Test", summary="Preserve")
        with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("DELETE FROM audit_auditevent")
        assert AuditEvent.objects.filter(pk=event.pk).exists()
    finally:
        call_command("migrate", "audit", "0003", verbosity=0)
