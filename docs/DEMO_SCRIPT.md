# 2-Minute Demo Script — "Right patient, right record"

The brief says **one problem per team, same scoring for all**, so the demo goes deep on the flagship
(Dr Vinita's problem) instead of skimming all nine. One closing line covers what else the platform does.

All patients shown are fictional seed data.

---

## Before you hit record (10 min)

1. Fresh data:
   ```
   .venv/bin/python manage.py migrate
   .venv/bin/python manage.py seed_hospice_data      # copy the printed doctor password
   .venv/bin/python manage.py runserver 127.0.0.1:8009
   ```
2. Log in at http://127.0.0.1:8009 as **doctor@gurunanakhospital.org** (on the care team for both look-alike pairs; no MFA prompt).
3. Browser: one window, other tabs closed, zoom 110–125%, bookmarks bar hidden, notifications off (Do Not Disturb).
4. Pre-open these tabs in order so you only click tab → tab:
   1. Ward Board — `/patients/ward-board/`
   2. Mohamed Ali Hassan (GNH-2026-0008) patient page
   3. (leave blank — you'll click *Prescribe* live)
5. Keep this cheat-sheet handy:

   | | Mohammed Ali Hassan | Mohamed Ali Hassan |
   |---|---|---|
   | Hospital No. | GNH-2026-0007 | **GNH-2026-0008** |
   | DOB | 03/02/1949 (77 yrs) | **11/10/1987** (39 yrs) |
   | Bed | Medical Ward (Male), Bed 2 | Medical Ward (Male), Bed 3 |
   | Diagnosis | Heart failure, **on warfarin** | Appendicitis post-op, **penicillin anaphylaxis** |

6. Record with macOS **Cmd + Shift + 5** → "Record selected portion" (or OBS). Mic on, do one dry run.

---

## The script (~280 spoken words ≈ 2:00)

| Time | Screen / action | Say |
|---|---|---|
| **0:00–0:12** | Login done, sitting on the dashboard. | "At Guru Nanak, two patients with the same name can lie in beds next to each other with completely different diagnoses. One wrong click puts a drug, a result or a note on the wrong person. We built a system that makes that hard to do." |
| **0:12–0:30** | Click sidebar **Ward Board & Name Alerts**. Point at the red alert group on *Medical Ward (Male)*, then *Medical Ward (Female)*. | "This is the live ward board. The system scans every admitted patient and groups look-alike names — even when they're spelled differently, like Mohammed and Mohamed, or written in a different order. Here: two Ali Hassans in beds 2 and 3, two Mary Otienos on the women's ward." |
| **0:30–0:52** | Click **Mohamed Ali Hassan**. Hover the red **Name alert** chip, scroll to the side-by-side table. | "Open either record and staff get an unmissable name alert with both patients side by side: hospital number, date of birth, bed, diagnosis. Anything that's identical is flagged red because it can't be used to tell them apart. Mohamed is 39 and post-op with a penicillin allergy. Mohammed is 77 and on warfarin." |
| **0:52–1:22** | Click **Prescribe**. Type `Amoxicillin` (dose and frequency are prefilled; set the amount to 500 mg if you like). In *Confirm patient identity* type the **other** patient's number `GNH-2026-0007` → **Save**. Show the red error. Replace with `11/10/1987` → **Save** → success message. | "Now the dangerous moment: prescribing. Because this patient has a look-alike, the system won't save anything until you confirm identity from the wristband. If I enter the other Mr Hassan's number — blocked. Nothing is written. With the correct date of birth, it saves, and the confirmation goes into a tamper-proof audit trail." |
| **1:22–1:45** | Click **Summary**. Scroll slowly: identity band → allergies → active meds → last visits → *Records linked across the hospital system*. | "Finally, the one-screen summary. Everything about this patient — allergies, active medicines, recent visits, care team, upcoming appointments — pulled from every module into one view, with a count of exactly which records are linked to this hospital number." |
| **1:45–2:00** | Back to the Ward Board (or the patient list showing *Name alert* badges). | "Tell them apart, link every record to the right person, one clear summary — that's Dr Vinita's problem solved, built on a full hospital system with appointments, referrals, pharmacy and rosters already running. Thank you." |

---

## If you have to cut time

- Drop the Summary scroll to 10 s (just show the top half).
- Skip the Female ward mention on the Ward Board.
- **Never cut** the blocked wrong-patient prescription. It's the moment judges remember.

## What not to claim

Keep the narration to what the demo actually shows. Don't say the system solves the other eight problems.
Lab results, test-name matching and formulary requests aren't built. Discharge follow-up, booking, health-camp
tracking, shift cover and AI visit notes are only partial (see `docs/HACKATHON_PLAN.md`). If judges ask, say:
"The foundations are there (referrals, appointments, rosters); those are next on our roadmap."

## Recovery tips while recording

- If the prescription form complains about another field, fill it and press Save again. The identity check runs on every save.
- Each successful take adds a medication record. Re-run `seed_hospice_data` only if you need a clean
  slate (it won't duplicate the seeded patients).
