"""LLM reads a drug label -> timing/food/spacing/side-effect rules as JSON, cached per drug.

    python extractor.py              # extract all eight test drugs (uses cache)
    python extractor.py metformin    # just one
    python extractor.py --force      # ignore the cache and re-extract

Every rule carries the exact label sentence behind it. After extraction, each quote
is checked against the label text. A lightly reworded quote is swapped for the real
sentence (original kept in "quote_repaired_from"); anything else is listed under
"unverified_quotes" so it can't reach "See the source" unnoticed. Then checker.py asks whether
each quote really says what its rule says, and holds back the rules it doesn't.
"""
import difflib
import json
import os
import re
import sys
from datetime import datetime, timezone

from config import GROQ_API_KEY
from fetch_test_labels import TEST_DRUGS, LABEL_DIR, slug
from label_excerpts import excerpt, sentences

RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'rules')
MODEL = os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')
ATTEMPTS = 2        # the model occasionally returns malformed JSON
REPAIR_MIN = 0.85   # how close a reworded quote must be to a real label sentence to swap it in

SYSTEM_PROMPT = '''You read US drug labels and extract the rules a patient needs to schedule their doses.

Use ONLY the label text you are given. Never add general medical knowledge: if the label does not
state a rule, use null (or an empty list). A missing rule is correct; an invented one is dangerous.

Every "quote" must be copied word for word from the label text: one sentence or less, no paraphrasing,
no "..." joins. Pick the sentence that states the rule most directly.

Return one JSON object with exactly these keys:
{
  "frequency": {"times_per_day": int|null, "min_hours_between_doses": number|null, "quote": str|null},
  "food": {
    "requirement": "with_food" | "empty_stomach" | "before_meal" | "any" | null,
    "minutes_before_food": number|null,      // e.g. "30 minutes before the first food" -> 30
    "hours_after_food": number|null,
    "quote": str|null
  },
  "specific_foods": [{"food": str, "rule": str, "quote": str}],          // e.g. grapefruit, dairy, coffee
  "time_of_day": {"when": "morning" | "evening" | "bedtime" | "any" | null, "quote": str|null},
  "separations": [{
    "from": str,                     // the other drug or product, e.g. "calcium carbonate", "antacids"
    "hours_before": number|null,     // THIS drug at least N hours BEFORE the other
    "hours_after": number|null,      // THIS drug at least N hours AFTER the other
    "quote": str                     // "N hours apart" (either order) -> hours_before = hours_after = N
  }],
  "other_instructions": [{"instruction": str, "quote": str}],           // e.g. stay upright 30 minutes
  "missed_dose": {"policy": str|null, "quote": str|null},
  "side_effects": {
    "common": [{"effect": str, "quote": str}],
    "serious": [{"effect": str, "quote": str}],
    "timing_or_food_linked": [{"effect": str, "linked_to": str, "quote": str}]
  }
}
Use typical adult oral dosing for frequency. List at most 8 common and 8 serious side effects.

Separations must come from an instruction about spacing doses (e.g. "take at least 4 hours apart from X").
Never build one from a clinical-study or pharmacokinetic description ("subjects were given...", "the drugs
were administered 12 hours apart"). If the label says spacing does NOT help ("even when administered 12 hours
apart", "administering at different times does not prevent the interaction"), there is no safe spacing: do not
list a separation; put it in other_instructions as "avoid using with X" with that quote.'''


def _label_text(label):
    return '\n\n'.join(f'### {name}\n{text}' for name, text in excerpt(label))


def _normalize(text):
    return re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()


def _quotes(rules):
    """Every (path, quote) in the rules, wherever it sits."""
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == 'quote' and isinstance(v, str) and v.strip():
                    found.append((path, v))
                else:
                    walk(v, f'{path}.{k}' if path else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f'{path}[{i}]')
    walk(rules, '')
    return found


def repair_quotes(rules, label):
    """Swap lightly reworded quotes for the real label sentence; return the ones that can't be fixed."""
    full = _normalize(' '.join(label['sections'].values()))
    label_sents = [s for text in label['sections'].values() for s in sentences(text)]
    unverified = []

    def fix(node, path):
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if k == 'quote' and isinstance(v, str) and v.strip() and _normalize(v) not in full:
                    best, score = _closest(v, label_sents)
                    if score >= REPAIR_MIN:
                        node[k] = best
                        node['quote_repaired_from'] = v
                    else:
                        unverified.append({'rule': path, 'quote': v, 'closest': best, 'similarity': round(score, 2)})
                elif isinstance(v, (dict, list)):
                    fix(v, f'{path}.{k}' if path else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                fix(v, f'{path}[{i}]')
    fix(rules, '')
    return unverified


def _closest(quote, label_sents):
    target = _normalize(quote)
    best, best_score = None, 0.0
    for s in label_sents:
        score = difflib.SequenceMatcher(None, target, _normalize(s), autojunk=False).ratio()
        if score > best_score:
            best, best_score = s, score
    return best, best_score


def _call_llm(drug, label_text, system_prompt=SYSTEM_PROMPT):
    from groq import Groq
    client = Groq(api_key=GROQ_API_KEY)
    for attempt in range(ATTEMPTS):
        try:
            response = client.chat.completions.create(
                model=MODEL,
                temperature=0,
                response_format={'type': 'json_object'},
                messages=[
                    {'role': 'system', 'content': system_prompt},
                    {'role': 'user', 'content': f'Drug: {drug}\n\nLabel text:\n\n{label_text}'},
                ],
            )
            return json.loads(response.choices[0].message.content)
        except Exception:
            if attempt == ATTEMPTS - 1:
                raise


def rules_path(name):
    return os.path.join(RULES_DIR, f'{slug(name)}.json')


def load_label(name):
    """Cached label for an ingredient; fetched from openFDA (and cached) the first time."""
    path = os.path.join(LABEL_DIR, f'{slug(name)}.json')
    if not os.path.exists(path):
        import openfda
        record = {'query': name, 'fetched_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                  'label': openfda.fetch_label(name)}
        os.makedirs(LABEL_DIR, exist_ok=True)
        with open(path, 'w') as f:
            json.dump(record, f, indent=2)
    with open(path) as f:
        return json.load(f)['label']


def load_cached_record(name):
    """The cached extraction record for this drug, or None. Never calls the network."""
    path = rules_path(name)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def load_cached_rules(name):
    """Rules already extracted (and checked) for this drug, or None. Never calls the network."""
    record = load_cached_record(name)
    return record['rules'] if record else None


def _save(path, record):
    os.makedirs(RULES_DIR, exist_ok=True)
    with open(path, 'w') as f:
        json.dump(record, f, indent=2)


def get_rules(name, force=False):
    """Cached rules for a drug; extracts (and caches) them if missing or the label changed."""
    label = load_label(name)
    path = rules_path(name)
    if not force and os.path.exists(path):
        with open(path) as f:
            cached = json.load(f)
        if cached.get('label_set_id') == label['set_id']:
            if 'quote_check' not in cached:
                import checker
                _save(path, checker.check_record(cached, label))
            return cached
    rules = _call_llm(name, _label_text(label))
    unverified = repair_quotes(rules, label)
    record = {
        'drug': name,
        'label_set_id': label['set_id'],
        'label_effective_time': label['effective_time'],
        'model': MODEL,
        'extracted_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'rules': rules,
        'unverified_quotes': unverified,
    }
    import checker   # second pass: does each quote really say what its rule says?
    _save(path, checker.check_record(record, label))
    return record


def main(args):
    force = '--force' in args
    names = [a for a in args if a != '--force']
    names = [' '.join(names).lower()] if names else list(TEST_DRUGS)
    failures = 0
    for name in names:
        try:
            record = get_rules(name, force=force)
        except Exception as e:
            failures += 1
            print(f'✗ {name}: {e}')
            continue
        bad = record['unverified_quotes']
        total = len(_quotes(record['rules']))
        repaired = json.dumps(record['rules']).count('quote_repaired_from')
        print(f"✓ {name}: {total} quoted rules, {total - len(bad)} quotes found in label"
              + (f" ({repaired} lightly reworded, fixed)" if repaired else '')
              + (f" — CHECK: {', '.join(b['rule'] for b in bad)}" if bad else ''))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
