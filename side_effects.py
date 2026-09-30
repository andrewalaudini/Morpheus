"""Side-effect check: does a symptom appear on the labels of the patient's drugs, and how often
is it reported to the FDA (FAERS)?

The label check searches the cached label text itself (not the LLM's summary), so every match
comes with the label's own sentence. A match counts as serious only when that sentence tells
patients to act urgently (tell a doctor right away, seek medical help, stop the drug immediately).
Merely appearing in the Warnings section isn't enough: labels list vague symptoms like nausea
there as possible signs of rare problems.
"""
import re
from concurrent.futures import ThreadPoolExecutor

import openfda
from extractor import load_label
from label_excerpts import sentences

# Everyday words -> words labels use, plus the MedDRA term FAERS files reports under
# (British spellings: that is how MedDRA writes them). Hand-written; free text also works.
SYMPTOMS = {
    'Nausea': (['nausea', 'nauseous', 'queasy'], 'NAUSEA'),
    'Vomiting': (['vomiting', 'vomit'], 'VOMITING'),
    'Diarrhea': (['diarrhea', 'diarrhoea', 'loose stools'], 'DIARRHOEA'),
    'Constipation': (['constipation'], 'CONSTIPATION'),
    'Stomach pain': (['abdominal pain', 'stomach pain', 'stomach ache', 'abdominal discomfort'], 'ABDOMINAL PAIN'),
    'Heartburn': (['heartburn', 'acid regurgitation', 'dyspepsia', 'indigestion'], 'DYSPEPSIA'),
    'Headache': (['headache'], 'HEADACHE'),
    'Dizziness': (['dizziness', 'dizzy', 'lightheaded', 'light-headedness', 'vertigo'], 'DIZZINESS'),
    'Muscle pain': (['myalgia', 'muscle pain', 'muscle ache', 'muscle aches', 'muscle weakness'], 'MYALGIA'),
    'Joint pain': (['arthralgia', 'joint pain'], 'ARTHRALGIA'),
    'Leg cramps': (['muscle cramps', 'muscle spasms', 'leg cramps', 'cramps'], 'MUSCLE SPASMS'),
    'Tendon pain': (['tendon', 'tendinitis', 'tendonitis'], 'TENDONITIS'),
    'Rash': (['rash'], 'RASH'),
    'Itching': (['pruritus', 'itching', 'itchy'], 'PRURITUS'),
    'Tiredness': (['fatigue', 'tiredness', 'asthenia', 'weakness'], 'FATIGUE'),
    'Trouble sleeping': (['insomnia', 'trouble sleeping', 'sleeplessness'], 'INSOMNIA'),
    'Fast or pounding heartbeat': (['palpitations', 'tachycardia', 'fast heartbeat', 'rapid heart'], 'PALPITATIONS'),
    'Chest pain': (['chest pain', 'angina'], 'CHEST PAIN'),
    'Shortness of breath': (['shortness of breath', 'dyspnea', 'trouble breathing', 'difficulty breathing'], 'DYSPNOEA'),
    'Swelling of ankles or legs': (['edema', 'swelling'], 'OEDEMA PERIPHERAL'),
    'Low blood sugar': (['hypoglycemia', 'low blood sugar'], 'HYPOGLYCAEMIA'),
    'Trouble swallowing': (['dysphagia', 'difficulty swallowing', 'trouble swallowing', 'odynophagia'], 'DYSPHAGIA'),
    'Yellow skin or eyes': (['jaundice', 'yellowing'], 'JAUNDICE'),
    'Dry mouth or thirst': (['dry mouth', 'thirst', 'dehydration'], 'DRY MOUTH'),
    'Nervousness': (['nervousness', 'anxiety', 'irritability'], 'NERVOUSNESS'),
    'Shaking': (['tremor', 'tremors', 'shaking'], 'TREMOR'),
    'Hair loss': (['alopecia', 'hair loss'], 'ALOPECIA'),
    'Ringing in the ears': (['tinnitus', 'ringing in the ears'], 'TINNITUS'),
}

# Where on a label a symptom is found, best source to quote first
LISTED_ORDER = ['adverse_reactions', 'spl_patient_package_insert', 'spl_medguide', 'information_for_patients',
                'patient_counseling_information', 'warnings_and_cautions', 'warnings', 'precautions',
                'boxed_warning', 'when_using', 'stop_use', 'ask_doctor', 'ask_doctor_or_pharmacist', 'do_not_use']
URGENT = re.compile(
    r'right away|at once|'
    r'(call|tell|contact|notify|consult) (your|their|a) (doctor|physician|healthcare provider|health ?care provider|'
    r'health practitioner)[^.]{0,40}(immediately|promptly)|'
    r'seek (immediate )?(medical|emergency) (attention|help|care)|get (emergency|medical) help|emergency room|'
    r'discontinue[^.]{0,60}immediately|stop (taking|using)[^.]{0,60}(and|then) (call|tell|contact|ask)',
    re.I)
QUOTE_MAX = 420
MIN_QUOTE = 40   # shorter sentences are numbered-list fragments, e.g. nausea 5.
# Sentences that mention a symptom word but are instructions, not side effects
NOT_A_SIDE_EFFECT = re.compile(r'swallow(ing)? (a |the |your )?(whole )?(pills?|capsules?|tablets?)', re.I)

MEDWATCH_URL = 'https://www.fda.gov/safety/medwatch-fda-safety-information-and-adverse-event-reporting-program'

_faers_cache = {}


def symptom_terms(symptom):
    """(label search words, FAERS term) for a symptom name or free text."""
    for name, (words, pt) in SYMPTOMS.items():
        if symptom.strip().lower() == name.lower():
            return words, pt
    text = symptom.strip().lower()
    return [text], text.upper()


def _clip(sentence, term):
    """Label tables flatten into very long 'sentences'; keep the part around the match."""
    if len(sentence) <= QUOTE_MAX:
        return sentence
    i = sentence.lower().find(term)
    start = max(0, i - QUOTE_MAX // 2)
    return ('…' if start else '') + sentence[start:start + QUOTE_MAX].strip() + '…'


def check_label(ingredient, words):
    """Is the symptom on this drug's label? Returns {'listed', 'serious', 'quote', 'serious_quote', 'section'}."""
    try:
        sections = load_label(ingredient)['sections']
    except Exception:
        return None
    pattern = re.compile(r'\b(' + '|'.join(re.escape(w) for w in words) + r')', re.I)
    hits = []
    for section in LISTED_ORDER:
        sents = sentences(sections.get(section, ''))
        for i, s in enumerate(sents):
            m = pattern.search(s)
            if m and not NOT_A_SIDE_EFFECT.search(s):
                if len(s) < MIN_QUOTE and i:
                    s = sents[i - 1] + ' ' + s   # a bare list item needs its heading
                hits.append((section, s, m.group(1).lower()))
    if not hits:
        return {'listed': False}
    # Quote a real sentence, not a fragment of a numbered list, when there is one
    section, sentence, term = next((h for h in hits if len(h[1]) >= MIN_QUOTE), hits[0])
    serious = next(((sec, s, t) for sec, s, t in hits if URGENT.search(s)), None)
    return {
        'listed': True,
        'section': section.replace('_', ' '),
        'quote': _clip(sentence, term),
        'serious': serious is not None,
        'serious_quote': _clip(serious[1], serious[2]) if serious else None,
    }


def faers(ingredient, pt):
    """(reports mentioning this reaction with the drug, all reports for the drug); cached."""
    key = (ingredient, pt)
    if key not in _faers_cache:
        try:
            count = openfda.faers_reaction_count(ingredient, pt)
            total = openfda.faers_total(ingredient)
            _faers_cache[key] = (count, total)
        except Exception:
            return None
    return _faers_cache[key]


def check_symptom(symptom, meds):
    """meds: [{'id', 'display_name', 'ingredient'}]. One result per medication."""
    words, pt = symptom_terms(symptom)
    with ThreadPoolExecutor(max_workers=6) as pool:
        counts = list(pool.map(lambda m: faers(m['ingredient'], pt), meds))
    results = []
    for med, count in zip(meds, counts):
        label = check_label(med['ingredient'], words) or {'listed': False, 'unknown': True}
        results.append(dict(label, med=med['display_name'], med_id=med['id'],
                            faers_count=count[0] if count else None, faers_total=count[1] if count else None))
    # Serious first, then listed, then the rest
    results.sort(key=lambda r: (not r.get('serious'), not r['listed'], r['med']))
    return {'symptom': symptom, 'faers_term': pt, 'results': results,
            'serious': any(r.get('serious') for r in results),
            'listed': any(r['listed'] for r in results)}
