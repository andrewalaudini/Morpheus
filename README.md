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
- `scheduler.py`: builds the day's pill times from label rules + routine; bends the least important rule if needed and says so
- `drug_classes.py`: what a product is (calcium carbonate = calcium, antacid, multivalent cation) so label wording matches the patient's meds
- `lifestyle.py`: what each label says about alcohol, grapefruit, dairy, coffee, exercise, sun, driving, smoking → `data/lifestyle/`
- `side_effects.py`: checks a logged symptom against each label and FDA adverse-event reports
- `demo.py`: the demo patient (six medications) recreated on startup when `DEMO_PASSWORD` is set
- `test_scheduler.py`: `python -m pytest -q` (needs `pip install pytest`)
- `label_excerpts.py`: trims labels to the rule-bearing text (used for the answer key and the extractor)

## Deploy on Render

`render.yaml` (repo root) describes the service. In Render: **New → Blueprint**, pick this repo,
then fill in the two secrets it asks for:

- `GROQ_API_KEY`: your Groq key (needed only to read labels of drugs not already in `data/`)
- `DEMO_PASSWORD`: password for the demo account `maria`, created on every start

The free plan resets the SQLite file whenever the app restarts (and it sleeps after 15 min
idle), so accounts made on the live site don't last; the demo account is rebuilt each start.
The first visit after sleeping takes ~30-50 s, so open the link before a demo.
