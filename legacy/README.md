# Legacy Microsoft Access Data Ingestion Utilities

This folder and associated management commands contain legacy data ingestion and one-off synchronization utilities used during the initial transition from the legacy Microsoft Access database (`Hospice V6.0_be.accdb`) to the Nairobi Hospice PCMS relational database (PostgreSQL / MySQL / SQLite).

## Security & Runtime Isolation

> [!CAUTION]
> **Production Guard**: These utilities are fail-closed and strictly barred from executing against any production environment.
> Every script and command imports `access_sync_guard.abort_if_production_access_sync()` at startup before running.

## Contained Utilities

1. `legacy/sync_access_data.py`: Initial schema and patient demographic mapping.
2. `legacy/sync_clinical_and_supply_data.py`: Clinical encounter, diagnosis, and pharmacy stock movement migration.
3. `legacy/sync_complete_access_master.py`: Complete reconciliation and verification against legacy master export.
4. `apps.patients.management.commands.import_access_data`: Django management command for batch importing legacy clinical records into SQLite/PostgreSQL.

## Driver & Dependencies (`pyodbc`)

- These migration utilities require the Windows Microsoft Access ODBC Driver (`DRIVER={Microsoft Access Driver (*.mdb, *.accdb)}`) and Python's `pyodbc` package.
- `pyodbc` is kept in dependencies solely for executing these local legacy ingestion scripts on Windows development workstations.

## Sunset & Deprecation Plan

- These scripts are retained for historical auditability and emergency re-ingestion of un-migrated historical archives.
- They are isolated from active application runtime dependencies and are ignored by standard production build pipelines.
- Once historical data validation is fully signed off by the hospice clinical records team, these scripts can be archived to offline cold storage.
