"""Fetch and cache the openFDA labels for the eight test drugs.

    python fetch_test_labels.py            # fetch all eight
    python fetch_test_labels.py metformin  # fetch just one

Each drug goes through the same path the app will use:
typed name -> RxNorm ingredient -> openFDA label. Results are saved to
data/labels/<drug>.json so extraction and the demo don't depend on the network.
"""
import json
import os
import sys
from datetime import datetime, timezone

import rxnorm
import openfda

LABEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'labels')

# name typed by the patient -> label-picking hints
TEST_DRUGS = {
    'levothyroxine': {},
    'alendronate': {},
    'calcium carbonate': {},
    # The brief's "with meals" rule is for immediate-release metformin
    'metformin': {'exclude_terms': ['extended-release', 'extended release']},
    'simvastatin': {},
    'omeprazole': {},
    'ciprofloxacin': {'exclude_terms': ['extended-release', 'extended release']},
    'furosemide': {},
}


def slug(name):
    return name.lower().replace(' ', '_')


def fetch_one(name, hints):
    record = {'query': name, 'fetched_at': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    try:
        norm = rxnorm.normalize(name)
    except Exception as e:
        norm = None
        record['rxnorm_error'] = str(e)
    record['rxnorm'] = norm
    ingredient = norm['ingredient'] if norm else name
    record['label'] = openfda.fetch_label(ingredient, exclude_terms=hints.get('exclude_terms', ()))
    return record


def main(names):
    os.makedirs(LABEL_DIR, exist_ok=True)
    failures = []
    for name in names:
        hints = TEST_DRUGS.get(name, {})
        try:
            record = fetch_one(name, hints)
        except Exception as e:
            failures.append(name)
            print(f'✗ {name}: {e}')
            continue
        path = os.path.join(LABEL_DIR, f'{slug(name)}.json')
        with open(path, 'w') as f:
            json.dump(record, f, indent=2)
        label = record['label']
        rx = record['rxnorm'] or {}
        print(f"✓ {name}: RxCUI {rx.get('rxcui', '?')} · {', '.join(label['brand_name']) or 'generic'} "
              f"({', '.join(label['manufacturer_name'])}) · {label['effective_time']} · "
              f"{len(label['sections'])} sections, from {label['labels_considered']} candidates")
        print(f"    {', '.join(label['sections'])}")
    print(f'\n{len(names) - len(failures)} of {len(names)} labels saved to {LABEL_DIR}')
    return 1 if failures else 0


if __name__ == '__main__':
    requested = [' '.join(sys.argv[1:]).lower()] if len(sys.argv) > 1 else list(TEST_DRUGS)
    sys.exit(main(requested))
