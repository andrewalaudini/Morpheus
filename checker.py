"""Second pass over extracted rules: does the label sentence actually say what the rule says?

The quote check in extractor.py only proves a quote is on the label. It can't catch a real
sentence turned into the wrong rule (omeprazole: "even when administered 12 hours apart"
became "keep 12 hours apart"). Here the LLM sees each rule as the app will apply it, the
quote, and the label text around the quote, and judges it. Rules it doesn't find supported
are held back: removed from what the scheduler and "Today's rules" use, kept for audit.

    python checker.py              # check every cached rules + lifestyle file not checked yet
    python checker.py metformin    # just one drug
    python checker.py --force      # re-check from the original, unchecked rules
"""
import copy
import json
import os
import sys
from datetime import datetime, timezone

from extractor import MODEL, RULES_DIR, _call_llm, _normalize, load_label
from label_excerpts import sentences

CONTEXT_BEFORE, CONTEXT_AFTER = 2, 1   # label sentences shown around each quote
VERDICTS = ('supported', 'not_supported', 'contradicted')

PROMPT = '''You check rules that a medication-scheduling app extracted from a US drug label.
For each rule you get: the rule as the app will apply it, the label quote it cites, and the label
text around that quote. Decide whether the label tells patients what the rule says.

- "supported": the label gives this instruction. Wording may differ, but numbers must match or follow
  directly (e.g. "one-half to one hour before breakfast" supports "at least 30 minutes before food").
- "not_supported": the label text does not give this instruction. For example it describes a clinical or
  pharmacokinetic study ("subjects were given..."), a lab finding, a different drug, product or dose, or
  the rule adds something the text does not say.
- "contradicted": the text says the opposite, or says the rule does not help
  (e.g. "even when administered 12 hours apart" contradicts "keep 12 hours apart").

Judge only against the label text given, never general medical knowledge.
Return one JSON object: {"results": [{"id": int, "verdict": "supported" | "not_supported" | "contradicted",
"reason": str}]} with one entry per rule id; "reason" is at most 20 words.'''

FOOD = {'with_food': 'Take with food', 'empty_stomach': 'Take on an empty stomach',
        'before_meal': 'Take before a meal', 'any': 'Take with or without food'}


# ── what to check ──────────────────────────────────────────────────────────

def _food_text(food):
    text = FOOD.get(food.get('requirement'), str(food.get('requirement')))
    if food.get('minutes_before_food'):
        text += f", at least {food['minutes_before_food']:g} minutes before food"
    if food.get('hours_after_food'):
        text += f", at least {food['hours_after_food']:g} hours after food"
    return text


def _separation_text(sep):
    before, after, other = sep.get('hours_before'), sep.get('hours_after'), sep.get('from')
    if before and after and before == after:
        return f'Keep at least {before:g} hours apart from {other}'
    parts = []
    if before:
        parts.append(f'at least {before:g} hours before {other}')
    if after:
        parts.append(f'at least {after:g} hours after {other}')
    return 'Take this drug ' + ' or '.join(parts) if parts else f'Keep apart from {other}'


def rule_items(rules):
    """(path, rule as the app applies it, quote) for every quoted scheduling rule."""
    items = []
    freq = rules.get('frequency') or {}
    if freq.get('quote') and (freq.get('times_per_day') or freq.get('min_hours_between_doses')):
        text = f"Take {freq['times_per_day']} time(s) per day" if freq.get('times_per_day') else 'Take'
        if freq.get('min_hours_between_doses'):
            text += f", at least {freq['min_hours_between_doses']:g} hours between doses"
        items.append((('frequency',), text, freq['quote']))
    food = rules.get('food') or {}
    if food.get('quote') and food.get('requirement'):
        items.append((('food',), _food_text(food), food['quote']))
    tod = rules.get('time_of_day') or {}
    if tod.get('quote') and tod.get('when'):
        items.append((('time_of_day',), 'Any time of day' if tod['when'] == 'any' else f"Take in the {tod['when']}",
                      tod['quote']))
    for i, sep in enumerate(rules.get('separations') or []):
        if sep.get('quote'):
            items.append((('separations', i), _separation_text(sep), sep['quote']))
    for i, f in enumerate(rules.get('specific_foods') or []):
        if f.get('quote'):
            items.append((('specific_foods', i), f"{f.get('food')}: {f.get('rule')}", f['quote']))
    for i, o in enumerate(rules.get('other_instructions') or []):
        if o.get('quote'):
            items.append((('other_instructions', i), o.get('instruction'), o['quote']))
    missed = rules.get('missed_dose') or {}
    if missed.get('quote') and missed.get('policy'):
        items.append((('missed_dose',), f"If a dose is missed: {missed['policy']}", missed['quote']))
    return items


def lifestyle_items(topics):
    return [((t,), f"{v['advice']} ({v['verdict']})", v['quote']) for t, v in topics.items() if v and v.get('quote')]


# ── checking ───────────────────────────────────────────────────────────────

def context(quote, label):
    """The label sentences around the quote, so a fragment is judged in its full sentence."""
    # A quote joined with "..." is looked up by its first part
    target = _normalize(quote.replace('…', '...').split('...')[0])
    for text in label['sections'].values():
        sents = sentences(text)
        norm = [_normalize(s) for s in sents]
        for i, s in enumerate(norm):
            # A label sentence inside a multi-sentence quote must be long enough to mean something ("2." isn't)
            if target and (target in s or (len(s) >= 25 and s in target)):
                # A quote spanning several sentences ends where its last sentence does
                j = i
                while j + 1 < len(norm) and len(norm[j + 1]) >= 25 and norm[j + 1] in target:
                    j += 1
                chunk = ' '.join(sents[max(0, i - CONTEXT_BEFORE):j + 1 + CONTEXT_AFTER])
                return chunk[:1500]
    return quote


def judge(name, items, label):
    """{index: (verdict, reason)} from one LLM call over all of a drug's rules."""
    if not items:
        return {}
    blocks = [f'Rule {i}: {text}\nQuote: "{quote}"\nLabel text: {context(quote, label)}'
              for i, (_, text, quote) in enumerate(items)]
    answer = _call_llm(name, '\n\n'.join(blocks), system_prompt=PROMPT)
    results = {}
    for r in answer.get('results') or []:
        if isinstance(r, dict) and r.get('verdict') in VERDICTS and isinstance(r.get('id'), int):
            results[r['id']] = (r['verdict'], r.get('reason') or '')
    return results


def _hold_back(container, path):
    """Remove one rule: list entries are dropped, single rules have every field cleared."""
    key = path[0]
    if len(path) == 2:
        container[key][path[1]] = None   # placeholder; compacted after all removals
    elif isinstance(container[key], dict) and key in ('frequency', 'food', 'time_of_day', 'missed_dose'):
        container[key] = {k: None for k in container[key]}
    else:
        container[key] = None


def check(name, data, label, kind='rules'):
    """Check one drug's rules (kind='rules') or lifestyle topics (kind='lifestyle').

    Returns (checked data, report). Nothing is held back for rules the LLM didn't rate;
    those are listed under "unrated" so they can be looked at."""
    items = rule_items(data) if kind == 'rules' else lifestyle_items(data)
    results = judge(name, items, label)
    checked = copy.deepcopy(data)
    held, unrated = [], []
    for i, (path, text, quote) in enumerate(items):
        if i not in results:
            unrated.append({'rule': '.'.join(map(str, path)), 'text': text, 'quote': quote})
            continue
        verdict, reason = results[i]
        if verdict != 'supported':
            held.append({'rule': '.'.join(map(str, path)), 'text': text, 'quote': quote,
                         'verdict': verdict, 'reason': reason})
            _hold_back(checked, path)
    for key, value in checked.items():
        if isinstance(value, list):
            checked[key] = [v for v in value if v is not None]
    report = {'model': MODEL, 'checked_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'rules_checked': len(items), 'held_back': held, 'unrated': unrated}
    return checked, report


def check_record(record, label, kind='rules'):
    """Check a cached rules/lifestyle record in place, keeping the unchecked original."""
    field = 'rules' if kind == 'rules' else 'topics'
    original = record.get(f'{field}_unchecked') or record[field]
    record[f'{field}_unchecked'] = original
    record[field], record['quote_check'] = check(record['drug'], original, label, kind)
    return record


# ── command line ───────────────────────────────────────────────────────────

def _check_file(path, kind, force):
    with open(path) as f:
        record = json.load(f)
    if 'quote_check' in record and not force:
        return record, False
    check_record(record, load_label(record['drug']), kind)
    with open(path, 'w') as f:
        json.dump(record, f, indent=2)
    return record, True


def main(args):
    from lifestyle import LIFESTYLE_DIR
    force = '--force' in args
    only = ' '.join(a for a in args if a != '--force').lower().replace(' ', '_')
    failures = 0
    for kind, folder in (('rules', RULES_DIR), ('lifestyle', LIFESTYLE_DIR)):
        for file in sorted(os.listdir(folder)):
            if not file.endswith('.json') or (only and file != f'{only}.json'):
                continue
            try:
                record, ran = _check_file(os.path.join(folder, file), kind, force)
            except Exception as e:
                failures += 1
                print(f'✗ {kind} {file}: {e}')
                continue
            report = record['quote_check']
            print(f"{'✓' if ran else '·'} {kind:9} {record['drug']}: {report['rules_checked']} checked, "
                  f"{len(report['held_back'])} held back" + (f", {len(report['unrated'])} unrated" if report['unrated'] else ''))
            for h in report['held_back']:
                print(f"    ✗ {h['verdict']}: {h['text']}  — {h['reason']}")
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
