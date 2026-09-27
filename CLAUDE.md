# Morpheus — Project Brief

## Context
Take-home assignment for a drug-development software startup (round 2 of interviews).
Deliverables: a working, interactive app using real data, plus a 5–10 minute demo video
(unlisted YouTube link) presented as if to a mixed room of end users and stakeholders.
**Deadline: Friday, October 2, 2026, 12:00 noon Berlin time.**

Builder: Drew. Prefers plain-language explanations, intuition before details, and one question at a time.

## The problem
Patients on several medications rarely know *when* to take each one. Drug labels contain
timing rules ("empty stomach," "with food," "4 hours apart from calcium," "at bedtime")
that are almost never explained. Mistimed doses weaken drugs or cause side effects.
Existing apps (Medisafe, MyTherapy, Apple Health) only remind you when *you* tell them to.
**Morpheus figures out when you should take each pill.**

## Who it's for
- **Users:** patients on multiple medications (especially older adults) and family caregivers.
- **Stakeholders:** pharmacists (safety review), doctors (side-effect summaries),
  insurers (adherence affects hospital visits and Medicare plan ratings).

## Branding
- Name: Morpheus. Red pill / blue pill nod — a guide that reveals what the label really says.
- Colors: red = alerts (conflicts, serious side effects); blue = on track.
- Logo idea: simple split red/blue capsule.
- Keep it a light nod: no movie quotes, images, fonts, or green code-rain look.
- Rule "why" button label: "See the source."

## Stack
- Python + Flask + SQLite, LLM via Groq API, deployed on Render.
- Small amount of JavaScript for the timeline, dose buttons, and reminders.
- **Reuse Socra's login and project structure** (GitHub: andrewalaudini/socra):
  login → personal dashboard, same auth/session/database patterns.

## Data sources
- **openFDA drug label API** (main source): dosage and administration, drug interactions,
  adverse reactions, warnings, boxed warning, information for patients.
- **openFDA FAERS**: how often a side effect is reported (context for the side-effect log).
- **RxNorm API (NLM)**: standardize drug names ("Synthroid" = levothyroxine) and power autocomplete.
  Note: RxNorm's *interaction* API was discontinued; interactions come from label text instead.

## Modules
| File | Job |
|---|---|
| `rxnorm.py` | User's typed drug name → standard drug ID |
| `openfda.py` | Fetch label for that drug; FAERS counts |
| `extractor.py` | LLM reads label text → rules as JSON (cached per drug) |
| `scheduler.py` | Builds the day's schedule from the rules |
| `app.py` | Auth, routes, dashboard, reminders, side-effect log |

## Rule format (per drug, extracted by the LLM)
- **Frequency:** times per day, minimum hours between doses.
- **Food:** with food / empty stomach / doesn't matter (plus specific foods: dairy, grapefruit, coffee).
- **Time of day:** morning / bedtime / any.
- **Separations:** e.g. keep 4 h from calcium/iron/antacids; which goes first if it matters.
- **Missed-dose policy:** take if within X hours of scheduled time, otherwise skip; never double.
- **Side effects:** common, serious, and any the label ties to timing or food.
- **Source quote:** the exact label sentence behind each rule.

The patient's **prescription** (dose and times per day) always overrides label defaults.
Cache extracted rules so the demo is fast and consistent.

## Scheduler (intuition)
- Day = 15-minute slots from wake to bedtime, with meals and events marked.
- "Empty stomach" = the label's window before/after meals (typically 30–60 min before or 2 h after).
- Separation rules = two pills' slots must be far enough apart.
- With a handful of drugs, search the reasonable arrangements and pick the best:
  all rules satisfied, and as few distinct pill times as possible (fewer times = better adherence).
- If nothing satisfies everything: relax the least important rule and **say plainly which rule was bent
  and why**, suggesting the patient ask a pharmacist.
- **Missed dose:** re-run for the rest of the day with the late pill locked at the time actually taken.

## Features
1. **Login** (Socra-style) → dashboard.
2. **Setup:** daily routine (wake, meals, bedtime, other events; optional meal tags like dairy/coffee)
   and add medications (RxNorm autocomplete, dose, times per day).
3. **Dashboard:**
   - "Next pill" card at the top.
   - Alerts banner (unresolved conflicts, serious side-effect flags) in red.
   - Current medications list; click a drug to see its rules with "See the source."
   - Daily timeline with meals, events, and pill times.
   - Taken / missed / late buttons on each dose.
4. **Missed-dose re-planning:** follow the drug's policy ("take now," "skip," "never double"),
   then re-plan the rest of the day and shift other pills if new conflicts appear.
5. **Reminders:** timeline + browser notifications. **Simulated clock** control for the demo.
6. **Side-effect log:** log symptom and time → match against the label's listed effects →
   flag serious ones ("contact your doctor now") → FAERS report counts → printable summary
   for doctor/pharmacist → link to FDA MedWatch.
7. **Timing link (stretch):** if a logged side effect is one the label ties to timing/food
   (e.g. metformin nausea on an empty stomach), suggest a schedule change and loop back to the scheduler.
   Patient confirms with a pharmacist first.

## Safety framing
Morpheus suggests; the pharmacist or doctor decides. It never tells a patient to stop a drug —
only to check with a professional. Show this clearly in the UI and in the demo.

## Test set (build first, with a hand-written answer key)
- Levothyroxine: empty stomach, morning, away from calcium/iron/antacids.
- Alendronate: first thing in the morning before food, stay upright afterward.
- Calcium carbonate: ~~with food~~ — not on the label (openFDA only has antacid labels: "chew as symptoms occur";
  calcium supplements are dietary supplements, outside the FDA drug label database).
- Metformin: with meals.
- Simvastatin: evening.
- Omeprazole: before a meal.
- Ciprofloxacin: keep apart from calcium and antacids.
- Furosemide: ~~morning~~ — not on any furosemide label (morning dosing is pharmacist convention, not label text).

**Decision (Sep 27): label-only rules.** Every rule Morpheus uses must come from a label quote.
If a label has no timing rule, Morpheus says "The label gives no timing rule for this drug — ask your
pharmacist" instead of filling it in. The answer key follows what the labels actually say.
(Possible later extra, only if time allows: a small, separately marked set of pharmacist tips with
public citations, e.g. MedlinePlus. Not planned.)

Score the LLM extraction against the answer key (e.g. "23 of 25 rules correct") — show this in the demo.

## Day-by-day plan
- **Sun:** RxNorm lookup + openFDA label fetch for all 8 drugs; read the raw text; write the rule
  format and answer key. Start LLM extraction.
- **Mon:** finish extraction, check against answer key, fix the prompt, cache results. Build the scheduler
  with conflict detection and explanation messages.
- **Tue:** UI: login, setup, dashboard, rule view with source quotes, timeline. **Deploy to Render.**
- **Wed:** missed-dose re-planning, reminders, simulated clock.
- **Thu:** side-effect log (matching, serious flags, FAERS, summary, MedWatch link); timing link if time.
  **Record the demo Thursday night.**
- **Fri morning:** fix issues, upload unlisted to YouTube, send before noon.

## If behind, cut in this order
1. Timing link
2. FAERS counts
3. Real browser notifications (keep the simulated clock)

Never cut: the scheduler, source quotes, missed-dose re-planning.

## Demo story
Open with a realistic patient: a 70-year-old on six meds whose thyroid pill keeps getting blocked by
her calcium. Show Morpheus fixing her day, handle a missed dose live, log a side effect.
Then speak briefly to each stakeholder: the patient, her daughter (caregiver), the pharmacist, the insurer.
Mention future ideas: caregiver accounts, weekday/weekend schedules.
