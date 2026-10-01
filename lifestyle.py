"""What a drug's label says about everyday things: alcohol, grapefruit, dairy, coffee, exercise,
sun, driving, smoking. Cached per drug in data/lifestyle/.

Topics a label never mentions are recorded as "not mentioned" without asking the LLM at all,
so it can't invent advice. For the rest, the LLM sees only the label sentences about that
topic and must quote one; quotes are checked against the label like the timing rules are.

    python lifestyle.py            # extract for every cached label
    python lifestyle.py metformin  # just one
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

from extractor import MODEL, _call_llm, load_label, repair_quotes
from fetch_test_labels import LABEL_DIR, slug
from label_excerpts import sentences

LIFESTYLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'lifestyle')

# topic -> (what patients call it, words labels use)
TOPICS = {
    'alcohol': ('Alcohol', r'\balcohol|\bethanol\b'),
    'grapefruit': ('Grapefruit', r'grapefruit'),
    'dairy': ('Dairy and calcium-fortified foods', r'\bdairy|\bmilk\b|yogurt|calcium-fortified'),
    'caffeine': ('Coffee and caffeine', r'caffeine|\bcoffee'),
    # "exercise caution" / "exercised with care" is the verb, not physical exercise
    'exercise': ('Exercise', r'\bexercis(e|es|ing)\b(?! (caution|care|judg))|physical activity|strenuous'),
    'sun': ('Sun exposure', r'sunlight|sun exposure|sunburn|photosensitiv|tanning|ultraviolet|\bsunlamp'),
    'driving': ('Driving', r'\bdriv(e|ing)\b|operat(e|ing) (heavy )?machinery'),
    'smoking': ('Smoking', r'\bsmok(e|ing|er)|tobacco|nicotine'),
}
MAX_SENTENCES = 8   # per topic, so the prompt stays small

PROMPT = '''You read US drug label excerpts and tell a patient what the label says about everyday activities.

Use ONLY the label text given. For each topic in the text, return what a patient should do, or null if
the text does not give patients any instruction about it (for example it only mentions the topic in a
lab test, a clinical-study table or an unrelated condition). Never add general medical knowledge.

Return one JSON object with exactly the topic keys you were given, each either null or:
{
  "verdict": "avoid" | "limit" | "caution" | "ok",
  "advice": str,   // a plain instruction to the patient, at most 14 words, e.g. "Avoid drinking grapefruit juice"
  "why": str,      // the label's reason in plain words, at most 18 words; "" if the label gives none
  "quote": str     // ONE sentence copied word for word from the label text that supports the advice
}
Verdicts describe what the PATIENT should do about the topic:
"avoid" = don't do it, or stop doing it (e.g. "quit smoking" is avoid);
"limit" = keep it small; "caution" = be careful / watch for effects;
"ok" = the label says it is fine or recommends doing it (e.g. regular exercise).
The advice must never be stronger than the label: "may be aggravated by alcohol" is caution, not avoid.'''


def topic_sentences(label):
    """Label sentences about each topic (with the sentence before, for context)."""
    found = {}
    for topic, (_, pattern) in TOPICS.items():
        rx = re.compile(pattern, re.I)
        hits = []
        for text in label['sections'].values():
            sents = sentences(text)
            for i, s in enumerate(sents):
                if rx.search(s) and len(s) < 900:
                    chunk = (sents[i - 1] + ' ' + s) if i and len(s) < 60 else s
                    if chunk not in hits:
                        hits.append(chunk)
        if hits:
            found[topic] = hits[:MAX_SENTENCES]
    return found


def path_for(name):
    return os.path.join(LIFESTYLE_DIR, f'{slug(name)}.json')


def load_cached(name):
    path = path_for(name)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)['topics']


def get_lifestyle(name, force=False):
    """Cached lifestyle advice for a drug; extracted on first use or when the label changed."""
    label = load_label(name)
    path = path_for(name)
    if not force and os.path.exists(path):
        with open(path) as f:
            cached = json.load(f)
        if cached.get('label_set_id') == label['set_id']:
            if 'quote_check' not in cached:
                import checker
                _save(path, checker.check_record(cached, label, kind='lifestyle'))
            return cached
    found = topic_sentences(label)
    topics = {t: None for t in TOPICS}
    if found:
        text = '\n\n'.join(f'[{t}]\n' + '\n'.join(f'- {s}' for s in hits) for t, hits in found.items())
        prompt = PROMPT + '\n\nTopics: ' + ', '.join(found)
        answer = _call_llm(name, text, system_prompt=prompt)
        for t in found:
            item = answer.get(t)
            if isinstance(item, dict) and item.get('verdict') in ('avoid', 'limit', 'caution', 'ok') and item.get('quote'):
                topics[t] = item
    unverified = repair_quotes(topics, label)
    # Advice whose quote isn't really on the label is dropped, not shown
    for u in unverified:
        topics[u['rule']] = None
    record = {'drug': name, 'label_set_id': label['set_id'], 'model': MODEL,
              'extracted_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'topics': topics, 'dropped_unverified': unverified}
    import checker   # second pass: does each quote really say what its advice says?
    _save(path, checker.check_record(record, label, kind='lifestyle'))
    return record


def _save(path, record):
    os.makedirs(LIFESTYLE_DIR, exist_ok=True)
    with open(path, 'w') as f:
        json.dump(record, f, indent=2)


def main(args):
    force = '--force' in args
    names = [a for a in args if a != '--force']
    names = [' '.join(names).lower()] if names else sorted(
        f[:-5].replace('_', ' ') for f in os.listdir(LABEL_DIR) if f.endswith('.json'))
    for name in names:
        try:
            rec = get_lifestyle(name, force=force)
        except Exception as e:
            print(f'✗ {name}: {e}')
            continue
        said = {t: v['verdict'] for t, v in rec['topics'].items() if v}
        print(f"✓ {name}: {said or 'nothing'}" + (f" (dropped {len(rec['dropped_unverified'])} unverified)" if rec['dropped_unverified'] else ''))


if __name__ == '__main__':
    main(sys.argv[1:])
