import importlib

import pytest
from django.db import connection
from django.db.utils import DatabaseError, IntegrityError

from apps.accounts.models import RoleChoices, StaffProfile, User
from apps.medications.models import MedicationStatement, MedicationStatusChoices, RouteChoices
from apps.operations.models import MovementTypeChoices, StockCategoryChoices, StockItem, StockMovement
from apps.patients.models import Patient, PatientStatusChoices, SexChoices

migration_0013 = importlib.import_module("apps.operations.migrations.0013_enforce_dispense_patient_rx_db_trigger")
create_triggers = migration_0013.create_triggers
drop_triggers = migration_0013.drop_triggers


@pytest.mark.django_db(transaction=True)
class TestDatabaseTriggersAndInvariants:
    @pytest.fixture(autouse=True)
    def setup_data(self, db):
        self.staff_user = User.objects.create_user(
            username="jane.doe",
            email="pharmacist.test@nairobihospice.or.ke",
            password="TestSecurePassword123!",
            first_name="Jane",
            last_name="Doe",
        )
        StaffProfile.objects.create(user=self.staff_user, role=RoleChoices.PHARMACIST)

        self.patient_a = Patient.objects.create(
            hospice_number="NH-2026-0101",
            first_name="John",
            last_name="Kamau",
            sex=SexChoices.MALE,
            date_of_birth="1975-05-12",
            status=PatientStatusChoices.ACTIVE,
            primary_diagnosis="Pancreatic Carcinoma",
        )
        self.patient_b = Patient.objects.create(
            hospice_number="NH-2026-0102",
            first_name="Mary",
            last_name="Wanjiku",
            sex=SexChoices.FEMALE,
            date_of_birth="1980-08-20",
            status=PatientStatusChoices.ACTIVE,
            primary_diagnosis="Breast Carcinoma",
        )
        self.stock_item = StockItem.objects.create(
            item_code="STK-001",
            name="Oral Morphine Solution 5mg/5ml",
            category=StockCategoryChoices.ESSENTIAL_MEDICINE,
            unit_of_measure="bottle",
            quantity_on_hand=500,
            unit_cost_kes=10.00,
        )
        self.med_statement_a = MedicationStatement.objects.create(
            patient=self.patient_a,
            medication_name="Oral Morphine Solution 5mg/5ml",
            dosage="10mg",
            route=RouteChoices.ORAL,
            frequency="q4h",
            status=MedicationStatusChoices.ACTIVE,
        )
        self.med_statement_b = MedicationStatement.objects.create(
            patient=self.patient_b,
            medication_name="Oral Morphine Solution 5mg/5ml",
            dosage="5mg",
            route=RouteChoices.ORAL,
            frequency="q4h",
            status=MedicationStatusChoices.ACTIVE,
        )

    def test_database_trigger_exists_in_sqlite(self):
        """Verify that the database triggers are installed in the database schema."""
        with connection.cursor() as cursor:
            if connection.vendor == "sqlite":
                cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'check_dispense_patient_rx_match%'"
                )
                triggers = [row[0] for row in cursor.fetchall()]
                assert "check_dispense_patient_rx_match_insert" in triggers
                assert "check_dispense_patient_rx_match_update" in triggers
            elif connection.vendor == "postgresql":
                cursor.execute(
                    "SELECT trigger_name FROM information_schema.triggers WHERE trigger_name = 'check_dispense_patient_rx_match_trg'"
                )
                rows = cursor.fetchall()
                assert len(rows) > 0

    def test_dispense_insert_with_matching_patient_succeeds(self):
        """Legitimate dispense matching the patient's own medication statement must succeed."""
        movement = StockMovement.objects.create(
            stock_item=self.stock_item,
            movement_type=MovementTypeChoices.DISPENSE,
            quantity=-50,
            balance_after=450,
            patient=self.patient_a,
            medication_statement=self.med_statement_a,
            recorded_by=self.staff_user,
            notes="Routine morphine dispensing",
        )
        assert movement.pk is not None
        assert movement.patient == self.patient_a
        assert movement.medication_statement == self.med_statement_a

    def test_dispense_insert_cross_patient_mismatch_fails_at_db_level(self):
        """Direct DB insert (bulk_create) attempting to link patient A's dispense to patient B's prescription must fail."""
        with pytest.raises((IntegrityError, DatabaseError)):
            StockMovement.objects.bulk_create(
                [
                    StockMovement(
                        stock_item=self.stock_item,
                        movement_type=MovementTypeChoices.DISPENSE,
                        quantity=-10,
                        balance_after=490,
                        patient=self.patient_a,  # Dispensed to Patient A
                        medication_statement=self.med_statement_b,  # Belongs to Patient B
                        recorded_by=self.staff_user,
                    )
                ]
            )

    def test_dispense_update_cross_patient_mismatch_fails_at_db_level(self):
        """Updating an existing valid dispense to reference a mismatched patient's prescription must be aborted by trigger."""
        movement = StockMovement.objects.create(
            stock_item=self.stock_item,
            movement_type=MovementTypeChoices.DISPENSE,
            quantity=-20,
            balance_after=480,
            patient=self.patient_a,
            medication_statement=self.med_statement_a,
            recorded_by=self.staff_user,
        )

        with pytest.raises((IntegrityError, DatabaseError)):
            StockMovement.objects.filter(pk=movement.pk).update(medication_statement=self.med_statement_b)

    def test_trigger_idempotent_recreation(self):
        """Verify that drop_triggers and create_triggers functions execute cleanly."""

        class MockSchemaEditor:
            def __init__(self, conn):
                self.connection = conn

        schema_editor = MockSchemaEditor(connection)
        drop_triggers(None, schema_editor)
        create_triggers(None, schema_editor)
