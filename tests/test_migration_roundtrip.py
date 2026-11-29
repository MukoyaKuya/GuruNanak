"""Automated test suite for migration round-trip and database trigger persistence."""

import pytest
from django.core.management import call_command
from django.db import connection


@pytest.mark.django_db(transaction=True)
class TestMigrationRoundtrip:
    def test_operations_trigger_migration_rollback_and_reapply(self):
        """
        Verify that rolling back the database trigger migration (0013 -> 0012)
        and re-applying it (0012 -> 0013) completes cleanly and restores the trigger.
        """
        if connection.vendor != "sqlite":
            pytest.skip("SQLite specific trigger existence check")

        # Verify trigger exists initially
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'check_dispense_patient_rx_match%'"
            )
            triggers = [r[0] for r in cursor.fetchall()]
            assert "check_dispense_patient_rx_match_insert" in triggers
            assert "check_dispense_patient_rx_match_update" in triggers

        # Rollback operations to migration 0012
        call_command("migrate", "operations", "0012", verbosity=0)

        # Triggers should be dropped
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'check_dispense_patient_rx_match%'"
            )
            triggers_after_rollback = [r[0] for r in cursor.fetchall()]
            assert len(triggers_after_rollback) == 0

        # Re-apply operations migration 0013
        call_command("migrate", "operations", "0013", verbosity=0)

        # Triggers must be restored and active
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'check_dispense_patient_rx_match%'"
            )
            triggers_restored = [r[0] for r in cursor.fetchall()]
            assert "check_dispense_patient_rx_match_insert" in triggers_restored
            assert "check_dispense_patient_rx_match_update" in triggers_restored

    def test_makemigrations_has_no_unapplied_model_changes(self):
        """Verify that model definitions and migration files are 100% synchronized."""
        try:
            call_command("makemigrations", "--check", "--dry-run", verbosity=0)
        except SystemExit as exc:
            assert exc.code == 0, "Model changes exist without corresponding migration files!"
