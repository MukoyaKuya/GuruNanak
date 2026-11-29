# ADR 0003: Database-Enforced Dispense and Patient Invariants

## Status
Accepted

## Context
In palliative pharmacy operations, controlled substances (e.g. Oral Morphine Solution, Fentanyl, Oxycodone) must strictly be dispensed against a valid prescription belonging specifically to the receiving patient. Application-layer validation in Django forms and serializers can be bypassed by bulk SQL operations, direct ORM updates, or administrative scripts.

## Decision
We implemented **Database Triggers (`check_dispense_patient_rx_match`)** across all supported database engines (SQLite, PostgreSQL, MySQL/MariaDB) to enforce the patient↔prescription match at the SQL engine level on both `INSERT` and `UPDATE` operations:

- Whenever `movement_type = 'DISPENSE'` and `medication_statement_id IS NOT NULL`, the database aborts the transaction if `medication_statement.patient_id != stockmovement.patient_id`.

## Consequences
- **Positive**: 100% defense against cross-patient medication statement mismatch, even during bulk inserts, data migrations, or direct database access.
- **Negative**: Requires maintaining engine-specific trigger SQL definitions in migration `0013_enforce_dispense_patient_rx_db_trigger.py` and dedicated contract test verification (`test_database_triggers_and_invariants.py`).
