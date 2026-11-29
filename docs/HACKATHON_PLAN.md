# Claude Impact Lab: Health — Last-Minute Plan

Branch: `last-minute-changes`. Goal: move the problems this HMS partly solves from **weak → strong**.
All demo data is fictional (seeded), never real patient data.

## Assessment snapshot

| Problem | Before | Target |
|---|---|---|
| ⭐ Right patient, right record (flagship) | 🟡 Partial (exact-duplicate registration guard, PDF report) | 🟢 |
| Follow-up after discharge | 🟡 Data only (`next_followup_date`, comms log); alerts defined but never raised | 🟢 |
| Cover for a missed shift | 🟡 Roster, leave conflicts, relief nominee; no "who's free with the right skills" | 🟢 |
| Lost after the health camp | 🟡 Referral pipeline; no camp tracking or call queue | 🟢 |
| Booking requests that slip | 🟡 Staff calendar; no free-slot view, no double-booking guard, no Kiswahili intake | 🟢 |
| Visit notes that take too long | 🟡 Free-text notes only | 🟢 |
| Same service, different names / "Where's my result?" / Medicine requests sent back | 🔴 No lab or formulary module | Stretch only |

## Tier 1 — Flagship: Right patient, right record

| # | Step | Status |
|---|---|---|
| 1 | Hospital ward + bed on `Patient` (`hospital_ward`, `bed_number`; distinct from home electoral `ward`) | ✅ Done |
| 2 | Look-alike engine `apps/patients/identity.py` — accent/order-insensitive, phonetic variants (Mohamed/Mohammed, Atieno/Atienoh, Catherine/Katherine) | ✅ Done |
| 3 | Name alerts everywhere: banner + side-by-side identifier comparison on patient page, list badge, search API `lookalike_count`, **Ward Board** (`/patients/ward-board/`) with colour-coded alert groups | ✅ Done |
| 4 | Positive-ID gate on encounter, ESAS, assessment and prescription forms when look-alikes exist (Hospital No. / IP No. / DOB), audited | ✅ Done |
| 5 | Record-matching review queue for legacy Access imports (confidence-scored, staff confirm) | ⏳ Next |
| 6 | One-screen clinical summary (`/patients/<id>/summary/`) incl. "records linked across the system" panel | ✅ Done (Claude-written handover summary: ⏳ optional) |
| 7 | Tests: `tests/test_patient_identity.py` (21 tests) | ✅ Done |

Privacy rules: look-alikes are searched across all live patients (a safety warning must not be hidden by
care-team scoping), but the *other* patient's diagnosis is shown only to users authorised for that patient.
Bed moves and identity confirmations are written to the immutable audit trail.

**Demo script** (after `python manage.py seed_hospice_data`):
1. Log in as the seeded nurse/doctor → *Ward Board & Name Alerts* → Medical Ward (Female) shows Mary Atieno Otieno (bed 4) and
   Mary Akinyi Otieno (bed 5) as an alert group; Medical Ward (Male) shows Mohammed / Mohamed Ali Hassan (beds 2, 3).
2. Open Mohamed Ali Hassan → red *Name alert* with side-by-side IDs, age, bed, diagnosis (appendicitis vs cardiac failure on warfarin).
3. Click *Prescribe* → form demands positive ID; entering the other Hassan's IP number is rejected.
4. Click *Summary* → one-screen view: allergies (penicillin anaphylaxis), active meds, last visits, care team, records per module.

## Tier 2 — Quick wins

### Follow-up after discharge
- Celery beat schedule (`config/celery.py`) + tasks in `apps/notifications/tasks.py` that raise the existing
  `FOLLOWUP_OVERDUE` / `MISSED_APPOINTMENT` notifications.
- `FollowUpCall` model (due date, outcome improved/same/worse/readmitted, satisfaction 1–5, comments), auto-created
  at +3 and +14 days after discharge or at `next_followup_date`.
- Call worklist for nurses/reception; bilingual (English/Kiswahili) reminder SMS via console / Africa's Talking sandbox.

### Cover for a missed shift
- `skills` on `StaffProfile`; "Mark absent → Find cover" ranks colleagues by: no shift that day, not on leave,
  same role, required skills, valid credentials, fewest hours this week.
- One-click cover request → accept creates `ShiftAssignment`, original marked `SWAPPED`.

### Lost after the health camp
- `HealthCamp` model + `HEALTH_CAMP` referral source; CSV import of camp sign-ups.
- Funnel dashboard: referred → contacted → booked → attended, with "waiting > 7 days" queue.

### Booking requests that slip
- Double-booking guard in `schedule_appointment`; free-slot finder from shifts minus appointments.
- `BookingRequest` inbox (public EN/SW form + phone-request entry) with suggested slots and one-click confirm.

### Visit notes that take too long
- "Draft note" button: shorthand bullets + patient context → Claude drafts a SOAP note; clinician edits/approves
  in a diff view before save; audit flags AI-assisted notes.

## Tier 3 — Stretch
- Lab catalogue with aliases + fuzzy matching (CBC = full blood count), order → result status timeline for reception.
- Formulary addition request with document checklist and pre-submission validation.

## Quality gate
`pytest -q`, `ruff check .`, `python manage.py makemigrations --check --dry-run` must pass before each push.
Pre-existing failures: 3 tests in `tests/test_access_sync_guard.py` reference legacy scripts deleted in commit `203e06f`.
