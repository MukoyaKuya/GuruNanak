# Prompt: generate the 2-minute demo video

Paste everything below the line into Claude Code, opened in this repository on the machine where the app is running.

---

You are producing a **2-minute narrated demo video (MP4, 1920×1080)** of our hospital management system for the
Claude Impact Lab: Health hackathon (Claude Community Kenya × Guru Nanak Ramgarhia Sikh Hospital). Judges will watch it
without us present, so it must stand on its own and explain the problem, our solution and the proof.

## The problem we solve (flagship: "Right patient, right record", Dr Vinita's problem)
> Patients with the same name but different diagnoses can be on the same ward. Staff must **(A) tell them apart**,
> **(B) link every record to the right person**, and **(C) pull records scattered across the hospital system into one clear summary.**

Every scene must make clear which of A, B or C it solves and **how**.

## The app
- Django HMS in this repo. Running at `http://127.0.0.1:8009` (public mirror:
  `<your Cloudflare tunnel URL>`). Check it responds before you start. If it doesn't,
  start it with `.venv/bin/python manage.py runserver 127.0.0.1:8009`.
- Login page `/`: role cards (Reception, Doctor, Nurse, Pharmacist); password field prefilled. Log in as
  **doctor@gurunanakhospital.org** (password is prefilled on the login page; never write it into files).
- Relevant features (read the code to confirm selectors; don't guess):
  - `apps/patients/identity.py`: look-alike name engine (order/accent-insensitive, phonetic variants).
  - `/patients/ward-board/` (`templates/patients/ward_board.html`): ward census with red look-alike alert groups.
  - Patient page (`templates/patients/patient_detail.html`): red "Name alert" chip, `#lookalike-alert` side-by-side table,
    **Prescribe** and **Summary** buttons, Ward/Bed strip.
  - Positive-ID gate (`templates/patients/partials/identity_gate.html`, input `name="identity_check"`) on prescription,
    encounter, ESAS and assessment forms. Wrong ID is rejected; correct hospital no./IP no./DOB saves and is audited.
  - `/patients/<uuid>/summary/`: one-screen summary + "Records linked across the hospital system" panel.
- All data is **fictional seed data**. Demo patients:

  | | Mohammed Ali Hassan | Mohamed Ali Hassan |
  |---|---|---|
  | Hospital No. | GNH-2026-0007 | GNH-2026-0008 |
  | DOB | 03/02/1949 (77) | 11/10/1987 (39) |
  | Bed | Medical Ward (Male), Bed 2 | Medical Ward (Male), Bed 3 |
  | Diagnosis | Heart failure, on warfarin | Post-op appendicitis, penicillin anaphylaxis |

  Also on Medical Ward (Female): Mary Atieno Otieno (bed 4) and Mary Akinyi Otieno (bed 5).

## Storyboard (total 2:00, ±5 s)

| # | Time | Problem | Screen actions | Narration (use verbatim or tighten; don't add claims) |
|---|---|---|---|---|
| 1 | 0:00–0:10 | Hook | Title card: "Right patient, right record · Guru Nanak Hospital HMS" over a blurred dashboard, then the login page, then click Doctor, then Sign in. | "At Guru Nanak, two patients with the same name can lie in neighbouring beds with completely different diagnoses. One wrong click puts a drug or a note on the wrong person. Here's how our system stops that." |
| 2 | 0:10–0:28 | **A** Tell them apart | Sidebar → Ward Board & Name Alerts. Slow scroll; highlight the Medical Ward (Male) alert group, then Medical Ward (Female). | "The live ward board compares every admitted patient and flags look-alike names, even when spelled differently, like Mohammed and Mohamed. Two Ali Hassans in beds 2 and 3; two Mary Otienos on the women's ward." |
| 3 | 0:28–0:50 | **A** Tell them apart | Open Mohamed Ali Hassan (GNH-2026-0008). Zoom/highlight the Name alert chip, then the side-by-side table (age, DOB, bed, diagnosis). | "Open either record and staff see an unmissable name alert with both patients side by side. Identical details are flagged red because they can't tell them apart. Mohamed is 39, post-surgery, allergic to penicillin. Mohammed is 77, on warfarin." |
| 4 | 0:50–1:22 | **B** Right record, right person | Click Prescribe → type "Amoxicillin" in the medication field (keep the prefilled dose) → type `GNH-2026-0007` in *Confirm patient identity* → Save → **hold 2 s on the red error** → clear, type `11/10/1987` → Save → success message. | "Now the dangerous moment: prescribing amoxicillin. Because this patient has a look-alike, nothing saves until identity is confirmed from the wristband. Enter the other Mr Hassan's number and it's blocked; nothing is written. Enter the correct date of birth and it saves, with the confirmation logged in a tamper-proof audit trail." |
| 5 | 1:22–1:47 | **C** One clear summary | Click Summary. Slow scroll: identity band → allergy strip → active medications (amoxicillin visible) → last visits → "Records linked across the hospital system". | "Finally, one clear summary: allergies, active medicines including the one we just prescribed, recent visits, care team and appointments, pulled from every part of the hospital system, with a count of the records linked to this patient." |
| 6 | 1:47–2:00 | Recap | Return to Ward Board, then end card: "A · Tell them apart  B · Right record, right person  C · One clear summary", team name, "All data fictional". | "Tell them apart, link every record to the right person, one clear summary. Dr Vinita's problem solved, inside a working hospital system. Thank you." |

On-screen captions: show a small lower-third label per scene, e.g. **"A · Tell them apart: Ward Board"**,
**"B · Right record: identity check before writing"**, plus burned-in subtitles of the narration.

## How to build it (suggested; adapt if a better tool is installed)
1. **Check the tools:** `ffmpeg`, Node + Playwright (the repo has `e2e/` with Playwright config), macOS `say`. Install what's
   missing (`brew install ffmpeg`, `npx playwright install chromium`). Tell me before installing anything else.
2. **Narration:** write each scene's line to `demo_video/narration/NN.txt`; synthesize with
   `say -v Samantha -r 175 -o NN.aiff`. Measure each clip's duration with `ffprobe`. If the total is over 2:00, tighten the
   wording (never drop scene 4) and regenerate.
3. **Screen capture:** write `demo_video/record.spec.js` (Playwright, Chromium, viewport 1920×1080, `recordVideo`)
   that performs the storyboard actions. Pace each scene to its narration clip length (`page.waitForTimeout`). Type with
   a visible per-character delay (~60 ms) and move/hover the mouse so actions are legible. Inject a CSS highlight
   (outline + soft glow) on the element being discussed, and remove it after.
   Resolve the patient UUID by searching for "Mohamed" in the UI or via `/patients/api/search/?q=Hassan` after login.
4. **Title/end cards and lower-thirds:** render with ffmpeg `drawtext` (or HTML pages captured by Playwright), using the
   app's brand blue `#0528E3` and white text.
5. **Assemble:** concatenate the video segments, overlay the narration (aligned per scene), burn in subtitles
   (generate an `.srt` from the narration timings), normalize audio (`loudnorm`), and export
   `demo_video/right_patient_right_record_demo.mp4` (H.264, AAC, 30 fps, 1080p).
6. **Verify:** `ffprobe` duration is between 1:55 and 2:05. Extract one frame per scene to `demo_video/frames/` and
   look at them to confirm the right screen is shown (alert visible, red error visible in scene 4, success message, summary).
   Fix and re-render if anything is wrong.

## Rules
- Use only the fictional seed data above. Never show or type real patient data. Don't show passwords on screen
  except the prefilled login field.
- Don't change application code to make the video work. If something in the UI blocks the storyboard, stop and
  tell me what's wrong.
- Database side-effects are limited to the one amoxicillin prescription (and its audit entry). Don't delete or
  modify other records.
- Narration must only claim what the video shows. Don't claim we solve the other hackathon problems.
- Keep everything in `demo_video/` (and add that folder to `.gitignore`); don't commit the MP4.

## Deliverables
1. `demo_video/right_patient_right_record_demo.mp4` (≈2:00, 1080p, narrated, captioned).
2. `demo_video/record.spec.js` and a `demo_video/build.sh` that regenerates the video end-to-end in one command.
3. A short report: final duration, per-scene timings, the frame-check results, and anything you had to tighten or skip.
