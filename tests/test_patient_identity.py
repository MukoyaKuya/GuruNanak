"""Right patient, right record: look-alike detection, positive ID gate, ward board, summary."""

from datetime import date

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from apps.accounts.models import RoleChoices
from apps.accounts.services import create_staff_user
from apps.audit.models import AuditEvent
from apps.care.models import CareTeamMember, CareTeamRoleChoices, EpisodeOfCare
from apps.encounters.models import Encounter
from apps.patients.identity import (
    find_lookalikes,
    name_similarity,
    sound_key,
    verify_identity_token,
)
from apps.patients.models import HospitalWardChoices, Patient, PatientStatusChoices, SexChoices

PW = "TestPassword123!"


def _user(role, tag):
    return create_staff_user(
        email=f"{tag}@example.test",
        username=tag,
        first_name=tag.title(),
        last_name="Tester",
        password=PW,
        role=role,
    )


def _patient(num, fn, ln, mn="", ward="", bed="", dob=date(1980, 1, 1), dx="Dx", status=PatientStatusChoices.ACTIVE):
    return Patient.objects.create(
        hospice_number=num,
        ip_op_number=f"IP-{num}",
        first_name=fn,
        middle_name=mn,
        last_name=ln,
        date_of_birth=dob,
        sex=SexChoices.FEMALE,
        primary_diagnosis=dx,
        hospital_ward=ward,
        bed_number=bed,
        status=status,
    )


def _on_team(patient, user):
    ep = EpisodeOfCare.objects.create(patient=patient)
    CareTeamMember.objects.create(
        episode=ep, staff_member=user.staff_profile, role=CareTeamRoleChoices.PRIMARY_DOCTOR, is_primary=True
    )


def _client(user):
    c = Client()
    c.force_login(user)
    return c


# --- Pure matching ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "a,b",
    [
        (("Mary", "Wanjiku"), ("Wanjiku", "Mary")),
        (("Mohamed", "Ali"), ("Mohammed", "Ali")),
        (("Muhammed", "Ali"), ("Mohamed", "Ali")),
        (("Grace", "Atieno"), ("Grace", "Atienoh")),
        (("Catherine", "Njeri"), ("Katherine", "Njeri")),
        (("José", "Otieno"), ("Jose", "Otieno")),
    ],
)
def test_lookalike_names_score_high(a, b):
    pa = Patient(first_name=a[0], last_name=a[1])
    pb = Patient(first_name=b[0], last_name=b[1])
    assert name_similarity(pa, pb) >= 0.85


@pytest.mark.parametrize(
    "a,b",
    [
        (("Mary", "Wanjiku"), ("Mary", "Akinyi")),
        (("Peter", "Otieno"), ("Peter", "Odhiambo")),
        (("Grace", "Achieng"), ("Grace", "Atieno")),
    ],
)
def test_distinct_names_score_low(a, b):
    pa = Patient(first_name=a[0], last_name=a[1])
    pb = Patient(first_name=b[0], last_name=b[1])
    assert name_similarity(pa, pb) < 0.85


def test_sound_key_variants():
    assert sound_key("Mohamed") == sound_key("Muhammed") == sound_key("Mohammed")
    assert sound_key("Philip") == sound_key("Filip")


def test_verify_identity_token_accepts_identifiers_and_dob():
    p = Patient(hospice_number="GNH-2026-0001", ip_op_number="081/21", date_of_birth=date(1968, 3, 14))
    assert verify_identity_token(p, "gnh 2026 0001")
    assert verify_identity_token(p, "081-21")
    assert verify_identity_token(p, "14/03/1968")
    assert verify_identity_token(p, "1968-03-14")
    assert not verify_identity_token(p, "15/03/1968")
    assert not verify_identity_token(p, "")
    assert not verify_identity_token(p, "GNH-2026-0002")


# --- Look-alike search ------------------------------------------------------------------


@pytest.mark.django_db
def test_find_lookalikes_ranks_same_ward_first_and_skips_dead_and_self():
    target = _patient("T-1", "Mary", "Otieno", ward=HospitalWardChoices.MEDICAL_FEMALE, bed="4")
    other_ward = _patient("T-2", "Mary", "Otieno", ward=HospitalWardChoices.SURGICAL)
    same_ward = _patient("T-3", "Mary", "Otienoh", mn="Akinyi", ward=HospitalWardChoices.MEDICAL_FEMALE, bed="5")
    _patient("T-4", "Mary", "Otieno", status=PatientStatusChoices.DECEASED)
    _patient("T-5", "John", "Kamau")

    matches = find_lookalikes(target)
    assert [m.patient.pk for m in matches] == [same_ward.pk, other_ward.pk]
    assert matches[0].same_ward is True
    assert [m.patient.pk for m in find_lookalikes(target, ward_only=True)] == [same_ward.pk]


@pytest.mark.django_db
def test_lookalike_diagnosis_hidden_for_patients_outside_care_team():
    doctor = _user(RoleChoices.DOCTOR, "doc1")
    mine = _patient("D-1", "Mohamed", "Hassan", dx="Appendicitis")
    _patient("D-2", "Mohammed", "Hassan", dx="Cardiac failure")
    _on_team(mine, doctor)

    [match] = find_lookalikes(mine, user=doctor)
    assert match.can_view_clinical is False
    assert "Diagnosis" not in [d.label for d in match.differences]
    assert "Hospital No." in [d.label for d in match.differences]


# --- Positive identification gate on clinical writes -----------------------------------


@pytest.mark.django_db
def test_encounter_requires_positive_id_when_lookalike_exists():
    doctor = _user(RoleChoices.DOCTOR, "doc2")
    p = _patient("E-1", "Mary", "Otieno", ward=HospitalWardChoices.MEDICAL_FEMALE, dob=date(1982, 3, 8))
    _patient("E-2", "Mary", "Otieno", mn="Akinyi", ward=HospitalWardChoices.MEDICAL_FEMALE)
    _on_team(p, doctor)
    c = _client(doctor)
    url = reverse("encounters:encounter_create", args=[p.pk])
    payload = {
        "encounter_type": "CLINIC_VISIT",
        "encounter_date": "2026-11-28",
        "location": "Ward",
        "reason": "Review",
        "clinical_notes": "Stable overnight.",
    }

    page = c.get(url)
    assert page.status_code == 200
    assert b"identity_check" in page.content and b"SAME WARD" in page.content

    blocked = c.post(url, payload)
    assert blocked.status_code == 200
    assert b"Positive identification required" in blocked.content
    assert b"Stable overnight." in blocked.content  # notes are not lost
    assert not Encounter.objects.filter(patient=p).exists()

    wrong = c.post(url, {**payload, "identity_check": "IP-E-2"})
    assert wrong.status_code == 200
    assert not Encounter.objects.filter(patient=p).exists()

    ok = c.post(url, {**payload, "identity_check": "08/03/1982"})
    assert ok.status_code == 302
    assert Encounter.objects.filter(patient=p).count() == 1
    assert AuditEvent.objects.filter(resource_type="PatientIdentityConfirmation", resource_id=str(p.pk)).exists()


@pytest.mark.django_db
def test_encounter_without_lookalike_needs_no_confirmation():
    doctor = _user(RoleChoices.DOCTOR, "doc3")
    p = _patient("E-3", "Unique", "Name")
    _on_team(p, doctor)
    c = _client(doctor)
    r = c.post(
        reverse("encounters:encounter_create", args=[p.pk]),
        {
            "encounter_type": "CLINIC_VISIT",
            "encounter_date": "2026-11-28",
            "location": "Clinic",
            "reason": "Review",
            "clinical_notes": "Fine.",
        },
    )
    assert r.status_code == 302
    assert Encounter.objects.filter(patient=p).count() == 1


# --- Bed assignment & ward board -------------------------------------------------------


@pytest.mark.django_db
def test_bed_assignment_rejects_occupied_bed_and_warns_on_lookalike():
    nurse = _user(RoleChoices.NURSE, "nurse1")
    occupant = _patient("B-1", "Mohammed", "Hassan", ward=HospitalWardChoices.MEDICAL_MALE, bed="2")
    p = _patient("B-2", "Mohamed", "Hassan")
    _on_team(p, nurse)
    c = _client(nurse)
    url = reverse("patients:patient_bed_assign", args=[p.pk])

    r = c.post(url, {"hospital_ward": "MEDICAL_MALE", "bed_number": "2"}, follow=True)
    p.refresh_from_db()
    assert p.hospital_ward == ""
    assert "already occupied" in str(list(r.context["messages"])[0])

    r = c.post(url, {"hospital_ward": "MEDICAL_MALE", "bed_number": "3"}, follow=True)
    p.refresh_from_db()
    assert (p.hospital_ward, p.bed_number) == ("MEDICAL_MALE", "3")
    msg = str(list(r.context["messages"])[0])
    assert "NAME ALERT" in msg and occupant.hospice_number in msg
    assert AuditEvent.objects.filter(resource_type="PatientBedAssignment", resource_id=str(p.pk)).exists()

    evil = c.post(url, {"hospital_ward": "MEDICAL_MALE", "bed_number": "3", "next": "https://evil.example/"})
    assert evil["Location"] == reverse("patients:patient_detail", args=[p.pk])


@pytest.mark.django_db
def test_pharmacist_cannot_assign_beds_or_view_ward_board():
    pharm = _user(RoleChoices.PHARMACIST, "pharm1")
    p = _patient("B-3", "Any", "One")
    c = _client(pharm)
    assert c.post(reverse("patients:patient_bed_assign", args=[p.pk]), {"hospital_ward": "SURGICAL"}).status_code == 403
    assert c.get(reverse("patients:ward_board")).status_code == 403


@pytest.mark.django_db
def test_ward_board_groups_lookalikes_and_hides_unauthorised_diagnosis():
    receptionist = _user(RoleChoices.RECEPTIONIST, "rec1")
    _patient("W-1", "Mary", "Otieno", ward=HospitalWardChoices.MEDICAL_FEMALE, bed="4", dx="SECRET-DX-ONE")
    _patient("W-2", "Mary", "Otieno", mn="Akinyi", ward=HospitalWardChoices.MEDICAL_FEMALE, bed="5")
    _patient("W-3", "Jane", "Kamau", ward=HospitalWardChoices.MEDICAL_FEMALE, bed="1")

    r = _client(receptionist).get(reverse("patients:ward_board"))
    assert r.status_code == 200
    assert r.context["alert_total"] == 2
    female = next(w for w in r.context["wards"] if w["code"] == "MEDICAL_FEMALE")
    assert len(female["alert_groups"]) == 1
    assert {p.hospice_number for p in female["alert_groups"][0]} == {"W-1", "W-2"}
    assert b"SECRET-DX-ONE" not in r.content


# --- Summary, search, list -------------------------------------------------------------


@pytest.mark.django_db
def test_summary_view_for_clinician_only():
    doctor = _user(RoleChoices.DOCTOR, "doc4")
    receptionist = _user(RoleChoices.RECEPTIONIST, "rec2")
    p = _patient("S-1", "Mary", "Otieno", ward=HospitalWardChoices.MEDICAL_FEMALE, bed="4", dx="Breast Ca")
    _patient("S-2", "Mary", "Otieno", ward=HospitalWardChoices.MEDICAL_FEMALE, bed="5")
    _on_team(p, doctor)

    r = _client(doctor).get(reverse("patients:patient_summary", args=[p.pk]))
    assert r.status_code == 200
    assert b"Breast Ca" in r.content and b"Name alert" in r.content
    assert dict((label, n) for label, n, _ in r.context["sources"])["Encounters / visit notes"] == 0
    assert _client(receptionist).get(reverse("patients:patient_summary", args=[p.pk])).status_code == 403


@pytest.mark.django_db
def test_search_api_and_detail_page_expose_name_alert():
    receptionist = _user(RoleChoices.RECEPTIONIST, "rec3")
    p = _patient("Q-1", "Grace", "Atieno", ward=HospitalWardChoices.MATERNITY, bed="9")
    _patient("Q-2", "Grace", "Atienoh")
    c = _client(receptionist)

    data = c.get(reverse("patients:api_search"), {"q": "Grace"}).json()
    row = next(r for r in data["results"] if r["hospice_number"] == "Q-1")
    assert row["lookalike_count"] == 1
    assert row["hospital_ward"] == "Maternity Ward" and row["bed_number"] == "9"

    detail = c.get(reverse("patients:patient_detail", args=[p.pk]))
    assert detail.status_code == 200
    assert b"lookalike-alert" in detail.content

    listing = c.get(reverse("patients:patient_list"))
    assert listing.status_code == 200
    assert b"Name alert" in listing.content


@pytest.mark.django_db
def test_seed_creates_lookalike_demo_on_shared_wards():
    call_command("seed_hospice_data", allow_outside_debug=True, verbosity=0)
    mary = Patient.objects.get(hospice_number="GNH-2026-0003")
    mo = Patient.objects.get(hospice_number="GNH-2026-0008")
    assert [m.patient.hospice_number for m in find_lookalikes(mary, ward_only=True)] == ["GNH-2026-0006"]
    assert [m.patient.hospice_number for m in find_lookalikes(mo, ward_only=True)] == ["GNH-2026-0007"]
