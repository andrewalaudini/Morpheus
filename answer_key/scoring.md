# Extraction scored against the hand-written answer key

Each drug × category cell is graded: **✓ correct**, **½ partly right**, **✗ wrong or missed**.
8 drugs × 9 categories = 72 cells. Model: `openai/gpt-oss-120b` via Groq (rules in `data/rules/`).
Grading was done by comparing the extracted rules with `answer_key.md` cell by cell; notes say why.

## Result

| | ✓ | ½ | ✗ |
|---|---|---|---|
| **All 72 cells** | **51** | 9 | 12 |
| **The 32 cells the scheduler uses** (food, time of day, separations, missed dose) | **26** | 3 | 3 |

Counting a half as half: **55.5 / 72 (77%)** overall, **27.5 / 32 (86%)** for the scheduling rules.

**After fixing error 1** (prompt change below, omeprazole re-extracted): the omeprazole separations cell becomes ✓,
so **52 ✓ / 9 ½ / 11 ✗ → 56.5 / 72 (78%)** overall and **27 ✓ / 3 ½ / 2 ✗ → 28.5 / 32 (89%)** for the
scheduling rules. The other seven drugs were not re-extracted, so their cells are unchanged.

## The errors that matter

1. **Omeprazole + clopidogrel (✗, safety-relevant).** The AI extracted "keep 12 hours apart". The label says the
   opposite: *"Concomitant use of clopidogrel with 80 mg omeprazole reduces the pharmacological activity of
   clopidogrel, even when administered 12 hours apart."* Spacing doesn't help; the quote check passed because the
   fragment exists on the label. Same pattern for atazanavir (a pharmacokinetic study description, not an instruction).
   **Fixed:** the extraction prompt now forbids separations built from study descriptions and treats "even when
   administered N hours apart" as *no safe spacing* ("avoid using with X" instead). Re-extracted, omeprazole has no
   separations and an instruction "avoid using with clopidogrel" quoting the label.
2. **Furosemide time of day (✗).** The label gives example times: *"once or twice daily (e.g., at 8 am and 2 pm)"*.
   The AI found no time rule, so Morpheus says "no timing rule — ask your pharmacist".
3. **Metformin separations (✗, harmless).** "Radiocontrast study" and "surgical procedure" were filed as separations
   with no hours; the scheduler ignores entries without hours. They belong under "stop before procedures".

## Cell by cell

| Drug | Freq | Food | Time | Separations | Other | Missed | SE common | SE serious | SE timing/food |
|---|---|---|---|---|---|---|---|---|---|
| Levothyroxine | ✗ none extracted | ✓ | ✓ | ✓ | ✓ none | ✓ none | ✓ none | ✗ toxicity missed | ✗ (foods captured under Food) |
| Alendronate | ✗ daily/weekly missed | ✓ | ✓ | ½ 30-min-first captured via Food, not Separations | ½ upright ✓, swallow whole missed | ✓ | ✓ | ✓ | ✗ "lessens effect" missed |
| Calcium carbonate | ✓ every 2 h | ✓ none | ✓ none | ✓ none | ½ got 19-tablet max, missed 2-week limit | ✓ none | ✓ none | ✓ none | ✓ none |
| Metformin | ½ "divided doses", no count | ✓ | ✓ none | ✗ procedures misfiled | ½ titration & surgery missed | ✓ none | ✓ | ✓ | ✓ |
| Simvastatin | ✓ once daily | ½ grapefruit ✓, "low-fat meal OK" missed | ✓ | ✓ none | ✗ "don't stop without provider" missed | ✓ | ✓ | ✓ | ✓ grapefruit |
| Omeprazole | ✓ | ✓ | ✓ (none fixed) | ✗ clopidogrel/atazanavir wrong | ✓ swallow whole | ✓ | ✓ | ✓ | ✗ (captured under Food) |
| Ciprofloxacin | ✓ 2×/day, 12 h | ✓ | ½ "any", label says morning & evening | ✓ 2 h before / 6 h after | ½ hydration ✓, no-crush & full course missed | ✓ | ✓ | ✓ | ✗ (dairy captured under Food) |
| Furosemide | ½ 6 h gap ✓, once/twice daily missed | ✓ none | ✗ "e.g. 8 am and 2 pm" missed | ✓ none | ✗ monitoring notes missed | ✓ none | ✓ none | ✓ none | ✓ none |

## Notes on the key

- A few key quotes are not word-for-word on the label (e.g. ciprofloxacin "Avoid concomitant administration of
  ciprofloxacin with dairy products…"; the label reads "Concomitant administration of ciprofloxacin tablets with dairy
  products… should be avoided…"). Grading used the meaning, not the exact quote.
- Several ✗ cells are rules the AI captured in a different category (foods under Food rather than "tied to timing or
  food"). They are graded strictly here; the app still uses them.

## Second check: does each quote say what its rule says? (`checker.py`)

The quote check only proves a quote is on the label; omeprazole showed a real sentence can still become the wrong
rule. `checker.py` now gives the LLM each rule as the app applies it, its quote, and the label sentences around the
quote, and asks: supported, not supported, or contradicted. Anything not supported is held back (not used by the
scheduler or Today's rules), kept in the rules file for audit, and shown on the medication as "N rules held back".

**Test on the original, wrong omeprazole rules:** both bad separations caught —
"keep 12 h apart from clopidogrel" → *contradicted* ("12-hour spacing does NOT prevent the interaction");
"2 h before atazanavir" → *not supported* ("study description, not a patient instruction").
The correct rules in the same file were kept.

**Run on the cached rules for all 9 drugs (55 rules + 17 lifestyle notes): 7 held back.**

| Drug | Held back | Right call? |
|---|---|---|
| Ciprofloxacin | Time of day "any" — *contradicted*: label says morning and evening | Yes (the ½ cell above) |
| Ciprofloxacin | Lifestyle "avoid strenuous exercise" | Yes — label lists it as a tendon-rupture risk factor, not an instruction |
| Simvastatin | Lifestyle "limit alcohol" | Yes — label names heavy drinking as a risk factor only |
| Omeprazole | "Avoid using with clopidogrel" | Yes for its quote (a study result); the label's direct "avoid" sentence wasn't the one cited |
| Alendronate | Antacids, calcium supplements "…because they reduce absorption" (2) | Strict — the label says to wait before taking them, not why |

None of the held-back rules changed a scheduled time: the only scheduling rule among them is ciprofloxacin's "any time",
which was a ½ cell. Every food, time-of-day and spacing rule graded ✓ above was kept.
