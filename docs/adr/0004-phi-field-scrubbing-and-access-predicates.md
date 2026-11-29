# ADR 0004: Role-Based Protected Health Information (PHI) Field-Level Scrubbing

## Status
Accepted

## Context
Front-desk receptionists, pharmacy staff, and operations managers require access to operational patient data (demographics, contact info, billing invoices, scheduling calendars) but must not view sensitive clinical diagnoses, symptom distress records (ESAS), or free-text palliative histories.

## Decision
We implemented **Field-Level Scrubbing in Selectors, Serializers, and Access Predicates (`apps/core/policies.py`)**:

1. **Centralized Policy**: `can_access_clinical_phi(user)` is the single authoritative predicate returning `False` for receptionists, pharmacists, and operations managers.
2. **Selector Scrubbing**: Selectors (e.g. `search_patients`) replace `primary_diagnosis` with `"[Protected Clinical Record]"` or remove clinical fields before returning data to non-clinical callers.
3. **Intake Sanitization**: Referral intake from front-desk staff replaces raw clinical reasons with standardized placeholder text (`"Palliative care intake evaluation requested."`).

## Consequences
- **Positive**: Prevents unauthorized disclosure of sensitive palliative diagnoses across all display surfaces without complicating front-desk operational workflows.
- **Negative**: Requires careful maintenance of serializer representations and test coverage across all 6 roles.
