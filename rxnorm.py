"""RxNorm (NLM RxNav) lookups: turn whatever the user typed into a standard drug.

"Synthroid", "levothyroxine sodium 50 mcg" and "levothyroxin" should all come back
as the ingredient levothyroxine with its RxNorm ID (RxCUI).
"""
import json
import os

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


NAMES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'rxnorm_displaynames.json')
_names = None


def _display_names():
    """RxNav's list of drug names meant for autocomplete, downloaded once and kept on disk."""
    global _names
    if _names is None:
        if not os.path.exists(NAMES_PATH):
            terms = _get('displaynames.json')['displayTermsList']['term']
            os.makedirs(os.path.dirname(NAMES_PATH), exist_ok=True)
            with open(NAMES_PATH, 'w') as f:
                json.dump(terms, f)
        with open(NAMES_PATH) as f:
            _names = json.load(f)
    return _names


def suggest(prefix, limit=8):
    """Autocomplete: drug names where a word starts with what the user is typing."""
    prefix = (prefix or '').strip().lower()
    if len(prefix) < 2:
        return []
    starts, inside = [], []
    for name in _display_names():
        low = name.lower()
        if low.startswith(prefix):
            starts.append(name)
        elif f' {prefix}' in low:
            inside.append(name)
    ranked = sorted(starts, key=len) + sorted(inside, key=len)
    return ranked[:limit]
