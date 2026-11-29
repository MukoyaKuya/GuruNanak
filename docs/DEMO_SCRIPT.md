# 2-Minute Demo Script: "Right patient, right record"

**Problem chosen:** the flagship, Dr Vinita's problem.

> *Patients with the same name but different diagnoses can be on the same ward. Staff must
> **(A) tell them apart**, **(B) link every record to the right person**, and **(C) pull records
> scattered across the hospital system into one clear summary.***

The brief says one problem per team, so the demo goes deep on this one. Each stage below lists
the part of the problem it solves (A, B or C), how the system solves it, what to click and what to say.
All patients are fictional seed data.

---

## Before you hit record

1. **URL:** <your Cloudflare tunnel URL> (or http://127.0.0.1:8009 locally)
2. **Login:** click the **Doctor** card. The demo password is prefilled on the login page.
3. **Pre-open tabs:** (1) Ward Board, (2) *Mohamed Ali Hassan* patient page.
4. **Browser:** zoom 110–125%, other tabs closed, Do Not Disturb on.
5. **Record:** macOS **Cmd + Shift + 5** → *Record selected portion*. Do one full dry run first.

**Cheat-sheet: the two patients you'll show**

| | Mohammed Ali Hassan | Mohamed Ali Hassan |
|---|---|---|
| Hospital No. | GNH-2026-0007 | **GNH-2026-0008** |
| Date of birth | 03/02/1949 (77 yrs) | **11/10/1987** (39 yrs) |
| Location | Medical Ward (Male), Bed 2 | Medical Ward (Male), Bed 3 |
| Diagnosis | Heart failure, **on warfarin** | Post-op appendicitis, **penicillin anaphylaxis** |

The other pair on the women's medical ward: *Mary Atieno Otieno* (bed 4, breast cancer) and *Mary Akinyi Otieno* (bed 5, diabetic foot).

---

## Stage 0: The hook (0:00–0:10)

| | |
|---|---|
| **Problem** | Setting the scene: same name, same ward, different diagnoses means a risk of wrong-patient errors. |
| **On screen** | Doctor dashboard, already logged in. |
| **Say** | "At Guru Nanak, two patients with the same name can lie in neighbouring beds with completely different diagnoses. One wrong click puts a drug, a result or a note on the wrong person. Here's how our system stops that." |

---

## Stage 1: Ward Board (0:10–0:28)

| | |
|---|---|
| **Problem solved** | **(A) Tell them apart:** staff must *know* there are look-alikes on the ward before anything goes wrong. |
| **How it's solved** | Every patient now has a hospital ward and bed. A name-matching engine compares every admitted patient. It ignores name order and accents and catches spelling variants (Mohamed/Mohammed, Atieno/Atienoh). Matches on the same ward are grouped into colour-coded **alert groups**. |
| **Do** | Sidebar → **Ward Board & Name Alerts**. Point at the red alert group on *Medical Ward (Male)*, then scroll to *Medical Ward (Female)*. |
| **Say** | "This is the live ward board. The system scans every admitted patient and flags look-alike names, even when they're spelled differently, like Mohammed and Mohamed. Here, two Ali Hassans in beds 2 and 3. On the women's ward, two Mary Otienos." |

---

## Stage 2: Name alert on the patient record (0:28–0:50)

| | |
|---|---|
| **Problem solved** | **(A) Tell them apart:** when a record is opened, staff need the details that tell the two people apart, not just a warning. |
| **How it's solved** | A red **Name alert** badge and a **side-by-side comparison**: hospital number, date of birth, age, ward/bed, phone and diagnosis. Any value that's identical in both patients is highlighted red because it *can't* be used to tell them apart. Clinicians only see the other patient's diagnosis if they're allowed to access that patient. |
| **Do** | Click **Mohamed Ali Hassan**. Hover the red **Name alert** chip, then scroll to the comparison table. |
| **Say** | "Open either record and you get an unmissable name alert with both patients side by side. Mohamed is 39, just out of surgery, with a penicillin allergy. Mohammed is 77, in heart failure, on warfarin. Same name, same ward, very different patients." |

---

## Stage 3: Confirm identity before writing (0:50–1:22)

| | |
|---|---|
| **Problem solved** | **(B) Link every record to the right person:** the moment of risk is *writing* a record: a prescription, note or assessment. |
| **How it's solved** | When a patient has a look-alike, the prescription, encounter, symptom-score and assessment forms **will not save** until staff confirm identity from the wristband (hospital number, IP number or date of birth). A wrong patient's details are rejected and nothing is written, and the typed notes aren't lost. Each successful confirmation goes into the **tamper-proof audit trail**. |
| **Do** | Click **Prescribe**. Type `Amoxicillin` (dose is prefilled). In *Confirm patient identity* type the **other** patient's number `GNH-2026-0007` → **Save** → the red error appears. Replace it with `11/10/1987` → **Save** → success message. |
| **Say** | "Now the dangerous moment: prescribing amoxicillin, to a ward where one Mr Hassan is allergic to penicillin. Because this patient has a look-alike, the system won't save until you confirm identity from the wristband. Enter the other Mr Hassan's number and it's blocked. Nothing is written. Enter the correct date of birth and it saves, and that confirmation is logged permanently." |

---

## Stage 4: One-screen summary (1:22–1:47)

| | |
|---|---|
| **Problem solved** | **(C) Pull scattered records into one clear summary.** |
| **How it's solved** | A **Summary** page brings together, from every module: identity and bed, allergies and alerts, active medicines, the last three visits, the latest symptom score, care team, upcoming appointments and follow-ups. A **"Records linked across the hospital system"** panel counts records per module (visits, assessments, medicines, documents, referrals, invoices…) for this hospital number, so nothing is hidden in another department. |
| **Do** | Click **Summary**. Scroll slowly: identity band → allergy strip → active medications (the amoxicillin you just added appears) → last visits → *Records linked* panel. |
| **Say** | "And finally, one clear summary. Allergies, active medicines, including the one we just prescribed, recent visits, care team and appointments, pulled from every part of the hospital system into one screen, with a count of exactly which records are linked to this patient." |

---

## Stage 5: Close (1:47–2:00)

| | |
|---|---|
| **Problem solved** | Recap of A, B and C. |
| **Do** | Back to the **Ward Board** (or *Patients* list showing the red *Name alert* badges). |
| **Say** | "Tell them apart, link every record to the right person, one clear summary. That's Dr Vinita's problem solved, inside a working hospital system that already runs appointments, referrals, pharmacy and staff rosters. Thank you." |

---

## Optional extra (only if you have spare seconds)

**Problem:** patients move beds, which creates new look-alike clashes.
**How:** on any patient page, use *Ward / Bed → Update bed*. Moving a patient onto a ward with a look-alike shows a **NAME ALERT** message. Choosing a bed that's already occupied is refused.
**Say:** "Even moving a patient triggers the check: put someone on a ward with a look-alike and staff are warned straight away."

## If you have to cut time
- Shorten Stage 4 to the top half of the summary (about 10 s).
- Skip the women's ward in Stage 1.
- **Never cut Stage 3.** The blocked wrong-patient prescription is the moment judges remember.

## Q&A: honest answers
- *"Does it solve the other problems?"* "Partly. Referrals, appointments, rosters and follow-up dates already exist. Reminders, health-camp tracking and shift-cover matching are next on our roadmap." (See `docs/HACKATHON_PLAN.md`.)
- *"What about patient privacy?"* "Look-alike warnings show to anyone treating the patient, but the other patient's diagnosis is only shown to staff allowed to see that record, and every view and confirmation is audited."
- *"Is this real data?"* "No. It's all fictional seed data, as the brief requires."

## Recovery tips
- If the prescription form complains about another field, fill it and press **Save** again. The identity check runs on every save.
- Each take adds a medication record. That's fine, or reset with `seed_hospice_data` between takes.
