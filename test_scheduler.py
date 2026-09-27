"""Scheduler checks on the real extracted rules in data/rules/.   python -m pytest -q"""
from scheduler import build_schedule, to_min

ROUTINE = {'wake_time': '07:00', 'breakfast_time': '08:00', 'lunch_time': '12:30',
           'dinner_time': '18:30', 'bed_time': '22:30'}
SHORT_DAY = {'wake_time': '07:00', 'breakfast_time': '07:30', 'lunch_time': '12:00',
             'dinner_time': '17:00', 'bed_time': '19:00'}


def med(name, times=1):
    return {'name': name, 'ingredient': name, 'times_per_day': times}


def times_of(result, name):
    return [d['minutes'] for d in result['doses'] if d['med'] == name]


def min_gap(xs, ys):
    return min(abs(x - y) for x in xs for y in ys)


DEMO = [med('levothyroxine'), med('calcium carbonate', 2), med('metformin', 2),
        med('simvastatin'), med('omeprazole'), med('furosemide')]
ALL = DEMO + [med('alendronate'), med('ciprofloxacin', 2)]


def test_demo_patient_keeps_thyroid_and_calcium_apart():
    r = build_schedule(ROUTINE, DEMO)
    assert r['ok'] and not r['bent_rules']
    levo = times_of(r, 'levothyroxine')
    assert min_gap(levo, times_of(r, 'calcium carbonate')) >= 4 * 60
    assert levo[0] <= to_min('08:00') - 30          # empty stomach, before breakfast
    assert r['pill_times'] == 3


def test_label_rules_hold_for_all_eight():
    r = build_schedule(ROUTINE, ALL)
    assert r['ok'] and not r['bent_rules']
    meals = [to_min(ROUTINE[k]) for k in ('breakfast_time', 'lunch_time', 'dinner_time')]
    assert all(any(m <= t <= m + 30 for m in meals) for t in times_of(r, 'metformin'))
    assert all(t >= to_min('17:00') for t in times_of(r, 'simvastatin'))
    # alendronate first; everything else at least 30 min later
    first = times_of(r, 'alendronate')[0]
    assert all(d['minutes'] >= first + 30 for d in r['doses'] if d['med'] != 'alendronate')
    # ciprofloxacin: 2 h before or 6 h after calcium
    for c in times_of(r, 'ciprofloxacin'):
        for ca in times_of(r, 'calcium carbonate'):
            assert (ca - c >= 120) or (c - ca >= 360)


def test_no_label_rule_is_said_plainly():
    r = build_schedule(ROUTINE, DEMO)
    furosemide = next(d for d in r['doses'] if d['med'] == 'furosemide')
    assert 'no timing rule' in furosemide['reasons'][0]['text']


def test_impossible_day_bends_spacing_gradually_and_says_so():
    r = build_schedule(SHORT_DAY, [med('levothyroxine'), med('calcium carbonate', 3), med('ciprofloxacin', 2)])
    assert r['ok'] and len(r['bent_rules']) == 1
    assert 'ciprofloxacin' in r['bent_rules'][0]['text'] and 'pharmacist' in r['bent_rules'][0]['text']
    assert min_gap(times_of(r, 'ciprofloxacin'), times_of(r, 'calcium carbonate')) >= 60


def test_missed_dose_replans_rest_of_day():
    locked = {('levothyroxine', 0): '10:15', ('furosemide', 0): '07:00', ('omeprazole', 0): '07:00'}
    r = build_schedule(ROUTINE, DEMO, locked=locked, earliest='10:15')
    assert times_of(r, 'levothyroxine') == [to_min('10:15')]
    assert all(t >= to_min('14:15') for t in times_of(r, 'calcium carbonate'))
    assert all(d['minutes'] >= to_min('10:15') for d in r['doses']
               if d['med'] not in ('furosemide', 'omeprazole'))
