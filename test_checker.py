"""Offline tests for checker.py: the LLM verdicts are faked, the rest is real."""
import checker
from extractor import load_label

RULES = {
    'frequency': {'times_per_day': 1, 'min_hours_between_doses': None, 'quote': 'once daily'},
    'food': {'requirement': 'before_meal', 'minutes_before_food': None, 'hours_after_food': None,
             'quote': 'Take omeprazole delayed-release capsules before meals.'},
    'time_of_day': {'when': None, 'quote': None},
    'separations': [
        {'from': 'clopidogrel', 'hours_before': 12, 'hours_after': 12, 'quote': 'the drugs were administered 12 hours apart'},
        {'from': 'atazanavir', 'hours_before': 2, 'hours_after': None, 'quote': 'omeprazole (40 mg daily, 2 hours before atazanavir)'},
    ],
    'specific_foods': [],
    'other_instructions': [],
    'missed_dose': {'policy': None, 'quote': None},
}


def test_rule_items_describe_rules_as_applied():
    texts = [text for _, text, _ in checker.rule_items(RULES)]
    assert texts == ['Take 1 time(s) per day', 'Take before a meal',
                     'Keep at least 12 hours apart from clopidogrel', 'Take this drug at least 2 hours before atazanavir']


def test_context_shows_the_whole_sentence_around_a_fragment():
    text = checker.context('the drugs were administered 12 hours apart', load_label('omeprazole'))
    assert 'does not prevent their interaction' in text   # the words that make the spacing rule wrong


def test_unsupported_rules_are_held_back(monkeypatch):
    monkeypatch.setattr(checker, 'judge', lambda name, items, label: {
        0: ('supported', ''), 1: ('supported', ''),
        2: ('contradicted', 'spacing does not help'), 3: ('not_supported', 'study description')})
    checked, report = checker.check('omeprazole', RULES, label=None)
    assert [s['from'] for s in checked['separations']] == []
    assert checked['food']['requirement'] == 'before_meal'
    assert [h['verdict'] for h in report['held_back']] == ['contradicted', 'not_supported']
    assert RULES['separations'][0]['from'] == 'clopidogrel'   # the original isn't changed


def test_unrated_rules_are_kept(monkeypatch):
    monkeypatch.setattr(checker, 'judge', lambda name, items, label: {})
    checked, report = checker.check('omeprazole', RULES, label=None)
    assert len(checked['separations']) == 2 and len(report['unrated']) == 4
