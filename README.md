# Morpheus

Figures out *when* to take each of your pills, from what the drug label actually says.
Built on Socra's login / dashboard / SQLite structure. See `CLAUDE.md` for the full brief.

## Setup

```
pip install -r requirements.txt
```

Create a `.env` file in this folder:
```
GROQ_API_KEY=your_key_here
SECRET_KEY=any_long_random_string
OPENFDA_API_KEY=optional_raises_rate_limit
```

## Run

```
python app.py                 # http://localhost:5000 → login → dashboard
python fetch_test_labels.py   # RxNorm + openFDA labels for the 8 test drugs → data/labels/
python extractor.py           # Groq reads each label → rules with quotes → data/rules/
```

## Files

- `app.py`: auth routes (same as Socra), dashboard page and API
- `database.py`: users, daily routine, medications, cached drug rules
- `rxnorm.py`: typed drug name → RxNorm ingredient + ID; autocomplete suggestions
- `openfda.py`: picks the best oral, single-ingredient label; FAERS counts
- `fetch_test_labels.py`: fetches and caches the 8 test-drug labels
- `extractor.py`: LLM turns a label into rules, checks every quote is really in the label, caches per drug
- `label_excerpts.py`: trims labels to the rule-bearing text (used for the answer key and the extractor)

On Render, set the service's root directory to `morpheus/`.
