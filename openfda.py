"""openFDA lookups: the drug label (main source of rules) and FAERS report counts."""
import requests
from config import OPENFDA_API_KEY

BASE = 'https://api.fda.gov'
TIMEOUT = 20

# Prescription (structured "PLR") label sections that can hold timing, food,
# interaction, missed-dose or side-effect information.
RX_SECTIONS = [
    'boxed_warning',
    'indications_and_usage',
    'dosage_and_administration',
    'contraindications',
    'warnings_and_cautions',
    'warnings',
    'precautions',
    'drug_interactions',
    'adverse_reactions',
    'clinical_pharmacology',
    'pharmacokinetics',
    'information_for_patients',
    'patient_counseling_information',
    'spl_patient_package_insert',
    'spl_medguide',
]

# Over-the-counter "Drug Facts" sections (calcium carbonate, OTC omeprazole)
OTC_SECTIONS = [
    'active_ingredient',
    'purpose',
    'directions',
    'do_not_use',
    'ask_doctor',
    'ask_doctor_or_pharmacist',
    'when_using',
    'stop_use',
]

LABEL_SECTIONS = RX_SECTIONS + OTC_SECTIONS


class NotFound(Exception):
    pass


def _get(path, **params):
    if OPENFDA_API_KEY:
        params['api_key'] = OPENFDA_API_KEY
    r = requests.get(f'{BASE}/{path}', params=params, timeout=TIMEOUT)
    if r.status_code == 404:
        # openFDA answers "no matches" with a 404
        raise NotFound(params.get('search', ''))
    r.raise_for_status()
    return r.json()


def _search_labels(search, limit=50):
    try:
        return _get('drug/label.json', search=search, limit=limit).get('results', [])
    except NotFound:
        return []


def _text(label, field):
    value = label.get(field)
    if isinstance(value, list):
        return '\n\n'.join(v.strip() for v in value if v)
    return (value or '').strip()


def _is_single_ingredient(label, ingredient):
    openfda = label.get('openfda', {})
    generic = [g.lower() for g in openfda.get('generic_name', [])]
    substances = openfda.get('substance_name', [])
    if not generic or len(substances) > 1:
        return False
    return all(ingredient in g and ' and ' not in g and ',' not in g for g in generic)


def _mentions_any(label, terms):
    if not terms:
        return False
    openfda = label.get('openfda', {})
    haystack = ' '.join([
        _text(label, 'description'),
        _text(label, 'spl_product_data_elements'),
        _text(label, 'package_label_principal_display_panel'),
        ' '.join(openfda.get('brand_name', [])),
    ]).lower()
    return any(t.lower() in haystack for t in terms)


def _score(label):
    """Prefer prescription labels with the most useful sections, then the newest."""
    openfda = label.get('openfda', {})
    is_rx = 'HUMAN PRESCRIPTION DRUG' in openfda.get('product_type', [])
    has_dosing = bool(label.get('dosage_and_administration') or label.get('directions'))
    sections = sum(1 for s in LABEL_SECTIONS if label.get(s))
    return (has_dosing, is_rx, sections, label.get('effective_time', ''))


def pick_label(labels, ingredient, exclude_terms=(), route='ORAL'):
    """Choose the best single-ingredient label out of openFDA search results.

    Narrows step by step, but never narrows to nothing: right route (pills, not
    injections or eye drops), then without exclude_terms (e.g. "extended-release").
    """
    ingredient = ingredient.lower()
    pool = [l for l in labels if _is_single_ingredient(l, ingredient)]
    if route:
        by_route = [l for l in pool if route in l.get('openfda', {}).get('route', [])]
        pool = by_route or pool
    filtered = [l for l in pool if not _mentions_any(l, exclude_terms)]
    pool = filtered or pool
    if not pool:
        return None
    return max(pool, key=_score)


def fetch_label(ingredient, exclude_terms=(), route='ORAL'):
    """Fetch the label for an ingredient; returns a trimmed dict or raises NotFound."""
    ingredient = ingredient.lower().strip()
    labels = _search_labels(f'openfda.generic_name:"{ingredient}" AND openfda.product_type:"HUMAN PRESCRIPTION DRUG"')
    label = pick_label(labels, ingredient, exclude_terms, route)
    considered = len(labels)
    if not label:
        # Some test drugs (e.g. calcium carbonate) are sold mostly over the counter
        otc = _search_labels(f'openfda.generic_name:"{ingredient}"')
        label = pick_label(otc, ingredient, exclude_terms, route)
        considered += len(otc)
    if not label:
        raise NotFound(ingredient)

    openfda = label.get('openfda', {})
    set_id = label.get('set_id')
    return {
        'ingredient': ingredient,
        'set_id': set_id,
        'label_id': label.get('id'),
        'effective_time': label.get('effective_time'),
        'version': label.get('version'),
        'brand_name': openfda.get('brand_name', []),
        'generic_name': openfda.get('generic_name', []),
        'manufacturer_name': openfda.get('manufacturer_name', []),
        'product_type': openfda.get('product_type', []),
        'route': openfda.get('route', []),
        'rxcui': openfda.get('rxcui', []),
        'source_url': f'https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}' if set_id else None,
        'labels_considered': considered,
        'sections': {s: _text(label, s) for s in LABEL_SECTIONS if label.get(s)},
    }


# ── FAERS (adverse event reports) ──

def faers_top_reactions(ingredient, limit=20):
    """Most-reported side effects for a drug: [{'term': 'NAUSEA', 'count': 1234}, ...]."""
    try:
        data = _get('drug/event.json',
                    search=f'patient.drug.openfda.generic_name:"{ingredient}"',
                    count='patient.reaction.reactionmeddrapt.exact',
                    limit=limit)
    except NotFound:
        return []
    return data.get('results', [])


def faers_reaction_count(ingredient, reaction):
    """How many FAERS reports mention this drug together with this reaction."""
    try:
        data = _get('drug/event.json',
                    search=f'patient.drug.openfda.generic_name:"{ingredient}" '
                           f'AND patient.reaction.reactionmeddrapt:"{reaction}"',
                    limit=1)
    except NotFound:
        return 0
    return data.get('meta', {}).get('results', {}).get('total', 0)


_totals = {}


def faers_total(ingredient):
    """How many FAERS reports mention this drug at all (for context: X of Y reports). Cached."""
    if ingredient not in _totals:
        try:
            data = _get('drug/event.json', search=f'patient.drug.openfda.generic_name:"{ingredient}"', limit=1)
            _totals[ingredient] = data.get('meta', {}).get('results', {}).get('total', 0)
        except NotFound:
            _totals[ingredient] = 0
    return _totals[ingredient]
