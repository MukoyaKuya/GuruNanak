"""Tests for apps.core shared kernel policies, mixins, utils, and MFA key decoupling."""

from decimal import Decimal

import pytest
from cryptography.fernet import Fernet
from django.test import RequestFactory
from django.views.generic import TemplateView

from apps.accounts.mfa import decrypt_mfa_secret, encrypt_mfa_secret
from apps.accounts.models import RoleChoices, StaffProfile, User
from apps.core.mixins import HtmxTemplateMixin
from apps.core.policies import (
    can_access_clinical_phi,
    can_conduct_clinical_encounters,
    can_manage_all_patients,
    can_prescribe,
    can_record_medications,
    can_register_patients,
    can_review_referrals,
    can_schedule_appointments,
    is_operations_manager,
)
from apps.core.utils import format_currency_kes, format_kenyan_phone, render_full_name


@pytest.mark.django_db
class TestCorePolicies:
    def test_role_predicates(self):
        superuser = User.objects.create_superuser(
            username="admin.test",
            email="admin@nairobihospice.or.ke",
            password="SecureAdminPassword123!",
            first_name="Admin",
            last_name="User",
        )
        doctor = User.objects.create_user(
            username="doctor.test",
            email="doctor@nairobihospice.or.ke",
            password="SecureDoctorPassword123!",
            first_name="Doc",
            last_name="Tor",
        )
        StaffProfile.objects.create(user=doctor, role=RoleChoices.DOCTOR)

        nurse = User.objects.create_user(
            username="nurse.test",
            email="nurse@nairobihospice.or.ke",
            password="SecureNursePassword123!",
            first_name="Nur",
            last_name="Se",
        )
        StaffProfile.objects.create(user=nurse, role=RoleChoices.NURSE)

        receptionist = User.objects.create_user(
            username="receptionist.test",
            email="receptionist@nairobihospice.or.ke",
            password="SecureReceptionPassword123!",
            first_name="Recep",
            last_name="Tion",
        )
        StaffProfile.objects.create(user=receptionist, role=RoleChoices.RECEPTIONIST)

        manager = User.objects.create_user(
            username="manager.test",
            email="manager@nairobihospice.or.ke",
            password="SecureManagerPassword123!",
            first_name="Mana",
            last_name="Ger",
        )
        StaffProfile.objects.create(user=manager, role=RoleChoices.MANAGER)

        pharmacist = User.objects.create_user(
            username="pharmacist.test",
            email="pharmacist@nairobihospice.or.ke",
            password="SecurePharmPassword123!",
            first_name="Phar",
            last_name="Macy",
        )
        StaffProfile.objects.create(user=pharmacist, role=RoleChoices.PHARMACIST)

        # PHI Access
        assert can_access_clinical_phi(superuser) is True
        assert can_access_clinical_phi(doctor) is True
        assert can_access_clinical_phi(nurse) is True
        assert can_access_clinical_phi(receptionist) is False
        assert can_access_clinical_phi(manager) is False
        assert can_access_clinical_phi(pharmacist) is False

        # Prescribing
        assert can_prescribe(doctor) is True
        assert can_prescribe(nurse) is False
        assert can_prescribe(receptionist) is False
        assert can_prescribe(pharmacist) is False

        # Medication recording
        assert can_record_medications(doctor) is True
        assert can_record_medications(nurse) is True
        assert can_record_medications(receptionist) is False

        # Patient Registration
        assert can_register_patients(receptionist) is True
        assert can_register_patients(doctor) is False
        assert can_register_patients(manager) is False

        # Appointments
        assert can_schedule_appointments(receptionist) is True
        assert can_schedule_appointments(doctor) is True
        assert can_schedule_appointments(manager) is False

        # Encounters
        assert can_conduct_clinical_encounters(doctor) is True
        assert can_conduct_clinical_encounters(receptionist) is False
        assert can_conduct_clinical_encounters(manager) is False

        # Management
        assert can_manage_all_patients(manager) is True
        assert can_manage_all_patients(superuser) is True
        assert can_manage_all_patients(doctor) is False

        # Operations Manager
        assert is_operations_manager(manager) is True
        assert is_operations_manager(superuser) is False
        assert is_operations_manager(doctor) is False

        # Referral Review
        assert can_review_referrals(doctor) is True
        assert can_review_referrals(manager) is True
        assert can_review_referrals(receptionist) is False

    def test_referrals_access_reexports_canonical_can_review_referrals(self):
        from apps.referrals.access import can_review_referrals as referrals_can_review

        assert referrals_can_review is can_review_referrals


class TestCoreUtils:
    def test_format_kenyan_phone(self):
        assert format_kenyan_phone("0712345678") == "+254712345678"
        assert format_kenyan_phone("254712345678") == "+254712345678"
        assert format_kenyan_phone("+254 712 345 678") == "+254712345678"
        assert format_kenyan_phone("0112345678") == "+254112345678"
        assert format_kenyan_phone(None) == ""
        assert format_kenyan_phone("") == ""

    def test_format_currency_kes(self):
        assert format_currency_kes(1500) == "KES 1,500.00"
        assert format_currency_kes(Decimal("2500000.50")) == "KES 2,500,000.50"
        assert format_currency_kes(0) == "KES 0.00"
        assert format_currency_kes(None) == "KES 0.00"

    def test_render_full_name(self):
        assert render_full_name("John", "Kamau") == "John Kamau"
        assert render_full_name("John", "Kamau", "Mwangi") == "John Mwangi Kamau"
        assert render_full_name("Jane", "Doe", None) == "Jane Doe"
        assert render_full_name("", "Doe") == "Doe"


class DummyHtmxView(HtmxTemplateMixin, TemplateView):
    template_name = "full_page.html"
    partial_template_name = "partial.html"


class TestHtmxTemplateMixin:
    def test_standard_request_returns_full_template(self):
        factory = RequestFactory()
        request = factory.get("/test/")
        view = DummyHtmxView()
        view.request = request
        assert view.get_template_names() == ["full_page.html"]

    def test_htmx_request_returns_partial_template(self):
        factory = RequestFactory()
        request = factory.get("/test/", HTTP_HX_REQUEST="true")
        view = DummyHtmxView()
        view.request = request
        assert view.get_template_names() == ["partial.html"]

    def test_htmx_boosted_request_returns_full_template(self):
        factory = RequestFactory()
        request = factory.get("/test/", HTTP_HX_REQUEST="true", HTTP_HX_BOOSTED="true")
        view = DummyHtmxView()
        view.request = request
        assert view.get_template_names() == ["full_page.html"]


class TestMfaKeyDecoupling:
    def test_custom_mfa_fernet_key(self, settings, monkeypatch):
        # Generate a valid independent Fernet key
        custom_key = Fernet.generate_key().decode("ascii")
        settings.PCMS_MFA_ENCRYPTION_KEY = custom_key
        monkeypatch.setenv("PCMS_MFA_ENCRYPTION_KEY", custom_key)

        secret = "JBSWY3DPEHPK3PXP"
        encrypted = encrypt_mfa_secret(secret)
        assert encrypted != secret
        decrypted = decrypt_mfa_secret(encrypted)
        assert decrypted == secret

    def test_mfa_rotation_with_multi_fernet(self, settings, monkeypatch):
        key1 = Fernet.generate_key().decode("ascii")
        key2 = Fernet.generate_key().decode("ascii")

        # Encrypt with key1
        settings.PCMS_MFA_ENCRYPTION_KEY = key1
        monkeypatch.setenv("PCMS_MFA_ENCRYPTION_KEY", key1)
        secret = "JBSWY3DPEHPK3PXP"
        encrypted_with_key1 = encrypt_mfa_secret(secret)

        # Rotate: configure key2 as primary, key1 as secondary
        settings.PCMS_MFA_ENCRYPTION_KEY = f"{key2},{key1}"
        monkeypatch.setenv("PCMS_MFA_ENCRYPTION_KEY", f"{key2},{key1}")

        # Decrypting old ciphertext must still succeed seamlessly
        decrypted = decrypt_mfa_secret(encrypted_with_key1)
        assert decrypted == secret
