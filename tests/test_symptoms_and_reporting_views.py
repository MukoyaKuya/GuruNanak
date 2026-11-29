"""Tests for symptoms views/selectors, reporting views/exports, and locked IP/OP generation."""

import pytest
from django.db import transaction
from django.urls import reverse

from apps.accounts.models import RoleChoices, StaffProfile, User
from apps.audit.models import AuditAction, AuditEvent
from apps.encounters.services import record_encounter
from apps.patients.services import generate_next_ip_op_number, register_patient
from apps.symptoms.models import SymptomTypeChoices
from apps.symptoms.selectors import get_patient_symptom_history, get_patient_symptom_trends
from apps.symptoms.services import record_esas_assessment


def _make_user(email: str, *, role: str, is_superuser: bool = False, is_staff: bool = False) -> User:
    user = User.objects.create_user(
        username=email.split("@")[0],
        email=email,
        password="TestPassword123!@#",
        first_name="Test",
        last_name=role.title(),
        is_superuser=is_superuser,
        is_staff=is_staff,
    )
    StaffProfile.objects.create(user=user, role=role, is_active_staff=True)
    return user


@pytest.mark.django_db
def test_symptoms_views_and_selectors(client):
    doctor = _make_user("symp-doc@test.local", role=RoleChoices.DOCTOR)
    nurse = _make_user("symp-nurse@test.local", role=RoleChoices.NURSE)
    receptionist = _make_user("symp-rec@test.local", role=RoleChoices.RECEPTIONIST)

    patient = register_patient(
        first_name="Amina",
        last_name="Wanjiku",
        primary_diagnosis="Breast Ca",
        created_by=receptionist,
        primary_doctor=doctor.staff_profile,
        primary_nurse=nurse.staff_profile,
        require_care_team=True,
    )

    # Receptionist cannot create ESAS records and sees empty symptom list
    client.force_login(receptionist)
    rec_list = client.get(reverse("symptoms:symptom_list"))
    assert rec_list.status_code == 200
    assert rec_list.context["total_count"] == 0
    assert client.get(reverse("symptoms:symptom_create", kwargs={"patient_id": patient.pk})).status_code == 403

    # Clinician GET & POST ESAS form
    client.force_login(doctor)
    get_resp = client.get(reverse("symptoms:symptom_create", kwargs={"patient_id": patient.pk}))
    assert get_resp.status_code == 200

    post_resp = client.post(
        reverse("symptoms:symptom_create", kwargs={"patient_id": patient.pk}),
        data={
            "pain": 8,
            "tiredness": 6,
            "drowsiness": 4,
            "nausea": 3,
            "appetite": 5,
            "breathlessness": 2,
            "depression": 3,
            "anxiety": 4,
            "wellbeing": 5,
            "constipation": 2,
            "clinical_notes": "Breakthrough pain spike overnight.",
        },
    )
    assert post_resp.status_code == 302

    # List view filtering (search, acute_distress, pain_spikes)
    list_all = client.get(reverse("symptoms:symptom_list"))
    assert list_all.status_code == 200
    assert list_all.context["total_count"] == 1
    assert list_all.context["acute_distress_count"] == 1
    assert list_all.context["pain_spikes_count"] == 1

    list_q = client.get(reverse("symptoms:symptom_list"), {"q": "Breakthrough"})
    assert len(list_q.context["symptom_records"]) == 1

    list_acute = client.get(reverse("symptoms:symptom_list"), {"filter": "acute_distress"})
    assert len(list_acute.context["symptom_records"]) == 1

    list_pain = client.get(reverse("symptoms:symptom_list"), {"filter": "pain_spikes"})
    assert len(list_pain.context["symptom_records"]) == 1

    # Selectors & Trend JSON endpoint
    history = get_patient_symptom_history(patient)
    assert history.count() == 1

    trends = get_patient_symptom_trends(patient)
    assert trends["pain"] == [8]
    assert trends["distress"] == [42]

    trend_resp = client.get(reverse("symptoms:symptom_trends_json", kwargs={"patient_id": patient.pk}))
    assert trend_resp.status_code == 200
    assert trend_resp.json()["pain"] == [8]

    # Add a low-distress record and verify trend series appends cleanly
    record_esas_assessment(
        patient=patient,
        symptom_scores={SymptomTypeChoices.PAIN: 2, SymptomTypeChoices.TIREDNESS: 1},
        clinical_notes="Pain controlled.",
        user=nurse,
    )
    trends_after = get_patient_symptom_trends(patient)
    assert trends_after["pain"] == [8, 2]


@pytest.mark.django_db
def test_reporting_redirects_dashboards_and_csv_phi_scrubbing(client):
    admin = _make_user("rep-admin@test.local", role=RoleChoices.ADMINISTRATOR, is_superuser=True, is_staff=True)
    manager = _make_user("rep-mgr@test.local", role=RoleChoices.MANAGER)
    doctor = _make_user("rep-doc@test.local", role=RoleChoices.DOCTOR)
    nurse = _make_user("rep-nurse@test.local", role=RoleChoices.NURSE)

    patient = register_patient(
        first_name="Joseph",
        last_name="Kamau",
        primary_diagnosis="Secret Clinical Diagnosis",
        created_by=admin,
        primary_doctor=doctor.staff_profile,
        primary_nurse=nurse.staff_profile,
        require_care_team=True,
    )
    record_encounter(
        patient=patient,
        encounter_type="HOME_VISIT",
        reason="Sensitive encounter reason",
        clinical_notes="Routine review",
        user=doctor,
    )

    # Index redirects by role
    assert client.get(reverse("index")).status_code == 200  # anonymous landing

    client.force_login(doctor)
    assert client.get(reverse("index")).url == reverse("reporting:clinical_dashboard")
    assert client.get(reverse("reporting:clinical_dashboard")).status_code == 200

    client.force_login(manager)
    assert client.get(reverse("index")).url == reverse("reporting:management_dashboard")
    assert client.get(reverse("reporting:management_dashboard")).status_code == 200

    # Manager CSV exports must scrub clinical PHI columns
    mgr_patients_csv = client.get(reverse("reporting:export_patients_csv"))
    assert mgr_patients_csv.status_code == 200
    mgr_p_text = mgr_patients_csv.content.decode("utf-8")
    assert "Primary Diagnosis" not in mgr_p_text
    assert "Secret Clinical Diagnosis" not in mgr_p_text

    mgr_encounters_csv = client.get(reverse("reporting:export_encounters_csv"))
    assert mgr_encounters_csv.status_code == 200
    mgr_e_text = mgr_encounters_csv.content.decode("utf-8")
    assert "Sensitive encounter reason" not in mgr_e_text

    # Administrator CSV exports include clinical columns and log EXPORT audits
    client.force_login(admin)
    assert client.get(reverse("index")).url == reverse("admin:index")
    admin_patients_csv = client.get(reverse("reporting:export_patients_csv"))
    assert "Primary Diagnosis" in admin_patients_csv.content.decode("utf-8")
    assert "Secret Clinical Diagnosis" in admin_patients_csv.content.decode("utf-8")

    admin_encounters_csv = client.get(reverse("reporting:export_encounters_csv"))
    assert "Sensitive encounter reason" in admin_encounters_csv.content.decode("utf-8")
    assert AuditEvent.objects.filter(action=AuditAction.EXPORT, resource_type="PatientDataExport").count() == 2
    assert AuditEvent.objects.filter(action=AuditAction.EXPORT, resource_type="EncounterDataExport").count() == 2


@pytest.mark.django_db
def test_generate_next_ip_op_number_locked_mode():
    admin = _make_user("ipop-admin@test.local", role=RoleChoices.ADMINISTRATOR, is_superuser=True)
    with transaction.atomic():
        first_num = generate_next_ip_op_number(lock=True)
        register_patient(first_name="First", last_name="Patient", ip_op_number=first_num, created_by=admin)
        second_num = generate_next_ip_op_number(lock=True)
    assert first_num != second_num
    assert int(second_num.split("/")[0]) == int(first_num.split("/")[0]) + 1


@pytest.mark.django_db
def test_care_plan_reviews_are_date_sensitive(client):
    from datetime import timedelta

    from django.utils import timezone

    from apps.care.models import CarePlan, CarePlanStatusChoices
    from apps.care.selectors import get_care_plans_due_for_review
    from apps.reporting.selectors import get_clinical_dashboard_data

    doctor = _make_user("due-doc@test.local", role=RoleChoices.DOCTOR)
    nurse = _make_user("due-nurse@test.local", role=RoleChoices.NURSE)
    admin = _make_user("due-admin@test.local", role=RoleChoices.ADMINISTRATOR, is_superuser=True)
    today = timezone.localdate()

    p_overdue = register_patient(
        first_name="Overdue",
        last_name="Patient",
        created_by=admin,
        primary_doctor=doctor.staff_profile,
        primary_nurse=nurse.staff_profile,
        require_care_team=True,
    )
    p_upcoming = register_patient(
        first_name="Upcoming",
        last_name="Patient",
        created_by=admin,
        primary_doctor=doctor.staff_profile,
        primary_nurse=nurse.staff_profile,
        require_care_team=True,
    )
    p_later = register_patient(
        first_name="Later",
        last_name="Patient",
        created_by=admin,
        primary_doctor=doctor.staff_profile,
        primary_nurse=nurse.staff_profile,
        require_care_team=True,
    )

    CarePlan.objects.create(
        patient=p_overdue,
        title="Overdue Plan",
        status=CarePlanStatusChoices.ACTIVE,
        review_date=today - timedelta(days=90),
        created_by=doctor,
    )
    CarePlan.objects.create(
        patient=p_upcoming,
        title="Next 7 Days Plan",
        status=CarePlanStatusChoices.ACTIVE,
        review_date=today + timedelta(days=3),
        created_by=doctor,
    )
    CarePlan.objects.create(
        patient=p_later,
        title="Future Plan",
        status=CarePlanStatusChoices.ACTIVE,
        review_date=today + timedelta(days=30),
        created_by=doctor,
    )

    data = get_clinical_dashboard_data(doctor)
    assert data["overdue_reviews_count"] == 1
    assert data["due_today_reviews_count"] == 0
    assert data["due_next_7_days_count"] == 1
    assert data["later_reviews_count"] == 1
    assert data["due_reviews_count"] == 2
    assert data["overdue_reviews_pct"] == 33
    assert data["due_next_7_days_pct"] == 33
    assert data["later_reviews_pct"] == 33

    # Selector honors include_overdue flag
    assert get_care_plans_due_for_review(days_ahead=7, include_overdue=True).count() == 2
    assert get_care_plans_due_for_review(days_ahead=7, include_overdue=False).count() == 1

    # Dashboard & care plan list render date-sensitive Overdue indicators
    client.force_login(doctor)
    dash_html = client.get(reverse("reporting:clinical_dashboard")).content.decode("utf-8")
    assert "1 overdue" in dash_html
    assert "1 (33%)" in dash_html

    care_html = client.get(reverse("care:care_plan_list")).content.decode("utf-8")
    assert "Overdue" in care_html
    assert "Next 7 Days" in care_html


@pytest.mark.django_db
def test_receptionist_can_assign_referral_to_clinician_without_triage_access(client):
    from apps.notifications.models import Notification
    from apps.referrals.services import create_referral

    receptionist = _make_user("ref-rec@test.local", role=RoleChoices.RECEPTIONIST)
    doctor = _make_user("ref-doc@test.local", role=RoleChoices.DOCTOR)

    referral = create_referral(
        patient_name="Faith Mwende",
        referring_facility="Kaviani Community Health Unit",
        primary_diagnosis="Pending Clinical Review",
        reason_for_referral="Palliative intake evaluation",
        created_by=receptionist,
    )

    client.force_login(receptionist)

    # Receptionist sees "Referrals & Intake" and "Assign" instead of clinical "Triage"
    list_html = client.get(reverse("referrals:referral_list")).content.decode("utf-8")
    assert "Referrals &amp; Intake" in list_html or "Referrals & Intake" in list_html
    assert "Assign" in list_html

    # Receptionist can assign the referral to a doctor for clinical triage
    assign_resp = client.post(
        reverse("referrals:referral_assign", kwargs={"pk": referral.pk}),
        data={"assigned_reviewer": str(doctor.pk)},
    )
    assert assign_resp.status_code == 302
    referral.refresh_from_db()
    assert referral.assigned_reviewer == doctor

    # Assigned doctor receives a triage notification
    assert Notification.objects.filter(recipient=doctor, title__icontains="Faith Mwende").exists()

    # Reassigning to a nurse notifies both the nurse (new assignee) and the doctor (previous assignee)
    nurse = _make_user("ref-nurse@test.local", role=RoleChoices.NURSE)
    reassign_resp = client.post(
        reverse("referrals:referral_assign", kwargs={"pk": referral.pk}),
        data={"assigned_reviewer": str(nurse.pk)},
    )
    assert reassign_resp.status_code == 302
    assert Notification.objects.filter(recipient=nurse, title__icontains="Reassigned to You").exists()
    assert Notification.objects.filter(recipient=doctor, title__icontains="Referral Reassigned").exists()

    # Receptionist still cannot clinically review/triage
    review_resp = client.post(
        reverse("referrals:referral_review", kwargs={"pk": referral.pk}),
        data={"status": "ACCEPTED", "review_notes": "Should be blocked"},
    )
    assert review_resp.status_code == 403

    # When assigned nurse accepts the referral, Receptionist receives a status notification
    client.force_login(nurse)
    nurse_review = client.post(
        reverse("referrals:referral_review", kwargs={"pk": referral.pk}),
        data={"status": "ACCEPTED", "review_notes": "Accepted for home-based palliative care."},
    )
    assert nurse_review.status_code == 302
    assert Notification.objects.filter(recipient=receptionist, title__icontains="Referral Accepted").exists()


@pytest.mark.django_db
def test_receptionist_patient_registration_defaults_status_without_error(client):
    from apps.patients.models import Patient, PatientStatusChoices

    receptionist = _make_user("reg-rec@test.local", role=RoleChoices.RECEPTIONIST)
    doctor = _make_user("reg-doc@test.local", role=RoleChoices.DOCTOR)
    nurse = _make_user("reg-nurse@test.local", role=RoleChoices.NURSE)

    client.force_login(receptionist)

    # Submitting without 'status' (hidden from receptionist form) must succeed and default to ACTIVE
    resp = client.post(
        reverse("patients:patient_register"),
        data={
            "first_name": "Mary",
            "last_name": "Njoroge",
            "sex": "F",
            "identification_type": "NATIONAL_ID",
            "county": "Nairobi",
            "preferred_language": "English",
            "marital_status": "MARRIED",
            "consultation_fee": "1200.00",
            "payment_method": "M-PESA (Paybill 981234)",
            "payment_reference": "QH3Y27725",
            "primary_nurse": str(nurse.staff_profile.pk),
            "primary_doctor": str(doctor.staff_profile.pk),
        },
    )
    assert resp.status_code == 302
    patient = Patient.objects.get(first_name="Mary", last_name="Njoroge")
    assert patient.status == PatientStatusChoices.ACTIVE

    # Missing required field renders clickable highlight hook with exact field name
    bad_resp = client.post(
        reverse("patients:patient_register"),
        data={"first_name": "", "last_name": "MissingFirst", "sex": "F"},
    )
    assert bad_resp.status_code == 200
    html = bad_resp.content.decode("utf-8")
    assert 'data-focus-field="first_name"' in html
    assert 'data-focus-field="status"' not in html
