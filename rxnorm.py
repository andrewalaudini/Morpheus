"""RxNorm (NLM RxNav) lookups: turn whatever the user typed into a standard drug.

"Synthroid", "levothyroxine sodium 50 mcg" and "levothyroxin" should all come back
as the ingredient levothyroxine with its RxNorm ID (RxCUI).
"""
import requests

BASE = 'https://rxnav.nlm.nih.gov/REST'
TIMEOUT = 15

# Ingredient term types: single ingredient, multiple ingredients, precise ingredient
INGREDIENT_TTYS = ('IN', 'MIN', 'PIN')


def _get(path, **params):
    r = requests.get(f'{BASE}/{path}', params=params, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def _properties(rxcui):
    return _get(f'rxcui/{rxcui}/properties.json').get('properties') or {}


def _ingredients(rxcui):
    """Ingredient concepts related to any RxCUI (brand, clinical drug, ...)."""
    data = _get(f'rxcui/{rxcui}/related.json', tty='IN')
    found = []
    for group in data.get('relatedGroup', {}).get('conceptGroup', []) or []:
        for c in group.get('conceptProperties', []) or []:
            found.append({'rxcui': c['rxcui'], 'name': c['name']})
    return found


def _candidates(term, max_entries=5):
    data = _get('approximateTerm.json', term=term, maxEntries=max_entries, option=1)
    return data.get('approximateGroup', {}).get('candidate', []) or []


def normalize(term):
    """Typed drug name -> {'rxcui', 'ingredient', 'matched'} or None if nothing matches."""
    term = (term or '').strip()
    if not term:
        return None
    seen = set()
    for cand in _candidates(term):
        rxcui = cand.get('rxcui')
        if not rxcui or rxcui in seen:
            continue
        seen.add(rxcui)
        props = _properties(rxcui)
        if props.get('tty') in INGREDIENT_TTYS:
            return {'rxcui': rxcui, 'ingredient': props['name'].lower(), 'matched': props['name']}
        ingredients = _ingredients(rxcui)
        if len(ingredients) == 1:
            ing = ingredients[0]
            return {'rxcui': ing['rxcui'], 'ingredient': ing['name'].lower(), 'matched': props.get('name', term)}
    return None


def suggest(prefix, limit=8):
    """Autocomplete: drug names that start like what the user is typing."""
    prefix = (prefix or '').strip()
    if len(prefix) < 3:
        return []
    names = []
    for cand in _candidates(prefix, max_entries=limit * 2):
        name = cand.get('name')
        if not name:
            name = _properties(cand['rxcui']).get('name')
        if name and name.lower() not in (n.lower() for n in names):
            names.append(name)
        if len(names) >= limit:
            break
    return names
