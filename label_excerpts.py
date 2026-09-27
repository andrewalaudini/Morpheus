"""Write answer_key/label_excerpts.md: the parts of each cached label that can hold a rule.

Dosing/directions sections are kept whole. From the other sections, every sentence
that mentions food, timing, spacing, missed doses or common/serious side effects.
Reading this is much faster than the full labels in data/labels/, which stay the
source of truth.
"""
import json
import os
import re

from fetch_test_labels import TEST_DRUGS, LABEL_DIR, slug

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'answer_key', 'label_excerpts.md')

CONTEXT = 2

WHOLE = ['boxed_warning', 'dosage_and_administration', 'directions', 'ask_doctor_or_pharmacist', 'when_using']

KEYWORDS = re.compile(
    r'\b(empty stomach|food|meals?|breakfast|lunch|dinner|supper|eating|'           # food
    r'grapefruit|dairy|milk|juice|coffee|'                                            # specific foods
    r'morning|evening|bedtime|at night|'                                              # time of day
    r'\d+ (to \d+ )?hours? (before|after|apart)|apart from|separate|'                 # spacing
    r'upright|lie down|'                                                              # position
    r'missed|miss a dose|double (the |your )?dose|'                                   # missed dose
    r'most common)\b',                                                                # side effects
    re.I)


def sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+|\s[•▪■]\s', ' '.join(text.split())) if s.strip()]


def excerpt(label):
    parts = []
    seen = set()  # patient leaflets repeat the same sentences
    for name, text in label['sections'].items():
        if name in WHOLE:
            parts.append((name, ' '.join(text.split())))
            continue
        sents = sentences(text)
        # Keep CONTEXT sentences before each match, so "apart from these agents" keeps its list
        keep = set()
        for i, s in enumerate(sents):
            if KEYWORDS.search(s) and s.lower() not in seen:
                keep.update(range(max(0, i - CONTEXT), i + 1))
        chunks, current = [], []
        for i in sorted(keep):
            if current and i != current[-1] + 1:
                chunks.append(current)
                current = []
            current.append(i)
        if current:
            chunks.append(current)
        bullets = []
        for chunk in chunks:
            new = [sents[i] for i in chunk if sents[i].lower() not in seen]
            seen.update(s.lower() for s in new)
            if new:
                bullets.append('- ' + ' '.join(new))
        if bullets:
            parts.append((name, '\n'.join(bullets)))
    return parts


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    lines = ['# Label excerpts for the answer key', '',
             'Whole dosing/directions sections, plus every sentence elsewhere that mentions food, timing, '
             'spacing, missed doses or side effects. Full text: `data/labels/<drug>.json`.', '']
    for name in TEST_DRUGS:
        rec = json.load(open(os.path.join(LABEL_DIR, f'{slug(name)}.json')))
        label = rec['label']
        lines += [f'## {name.title()}', '',
                  f"{', '.join(label['brand_name'])} — {', '.join(label['manufacturer_name'])}, "
                  f"label date {label['effective_time']}. [DailyMed]({label['source_url']})", '']
        for section, text in excerpt(label):
            lines += [f"### {section.replace('_', ' ').title()}", '', text, '']
    with open(OUT, 'w') as f:
        f.write('\n'.join(lines))
    print(f'Wrote {OUT}')


if __name__ == '__main__':
    main()
