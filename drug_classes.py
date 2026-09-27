"""What a product *is*, so label wording can be matched to the patient's medications.

Labels name categories ("antacids", "multivalent cation-containing products",
"products containing calcium, iron or zinc"); patients add ingredients ("calcium
carbonate"). This module says which categories an ingredient belongs to. It holds
no timing rules; those still come only from label quotes.
"""
import re

# Metals whose ions bind drugs like levothyroxine and ciprofloxacin in the gut
METALS = {
    'calcium': 'calcium',
    'magnesium': 'magnesium',
    'aluminum': 'aluminum',
    'aluminium': 'aluminum',
    'ferrous': 'iron',
    'ferric': 'iron',
    'iron': 'iron',
    'zinc': 'zinc',
}

ANTACIDS = {
    'calcium carbonate', 'magnesium hydroxide', 'aluminum hydroxide', 'magnesium carbonate',
    'magnesium trisilicate', 'sodium bicarbonate',
}

# Label phrases that contain a metal word but are about something else
FALSE_FRIENDS = ['calcium channel', 'calcium-fortified', 'calcium fortified', 'serum calcium', 'blood calcium']


def _normalize(text):
    return re.sub(r'[^a-z0-9]+', ' ', (text or '').lower()).strip()


def tags_for(ingredient):
    """Every name a label might use for this ingredient."""
    name = _normalize(ingredient)
    tags = {name}
    metals = {metal for word, metal in METALS.items() if re.search(rf'\b{word}\b', name)}
    if metals:
        tags |= metals
        tags |= {'multivalent cation', 'cation', 'mineral'}
    if name in ANTACIDS:
        tags.add('antacid')
    return tags


def mentions(label_text, ingredient):
    """Does this label phrase (e.g. a separation's "from") cover this ingredient?"""
    text = ' ' + (label_text or '').lower() + ' '
    for phrase in FALSE_FRIENDS:
        text = text.replace(phrase, ' ')
    text = _normalize(text)
    return any(re.search(rf'\b{re.escape(tag)}s?\b', text) for tag in tags_for(ingredient))
