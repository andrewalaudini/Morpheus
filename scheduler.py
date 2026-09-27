"""Builds the day's pill schedule from label rules and the patient's routine.

Intuition: the day is 15-minute slots from wake to bedtime. Each rule rules out some
slots (empty stomach, morning, 4 h from calcium...). With a handful of drugs we search
the arrangements that satisfy every rule and keep the one with the fewest distinct pill
times. If none exists, we bend the least important rule, say which one, and why.

Rule importance (least important is bent first):
  1. time of day   2. food   3. spacing from other drugs.  Spacing between doses of the
  same drug is never bent.

The prescription (times per day) always overrides the label.
"""
import itertools
import json
import os

from drug_classes import mentions
from fetch_test_labels import slug

RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'rules')

SLOT = 15
# How the scheduler reads label wording that has no number attached
EMPTY_BEFORE_MIN = 30        # "empty stomach": at least 30 min before a meal...
EMPTY_AFTER_MIN = 120        # ...or 2 h after one
BEFORE_MEAL_MIN = (60, 30)   # "before a meal": 30-60 min before it
WITH_FOOD_MIN = 30           # "with food": from the start of a meal to 30 min in
MORNING_END = 12 * 60
EVENING_START = 17 * 60
BEDTIME_WINDOW = 60
MAX_COMBOS = 120             # per drug, best-first; keeps the search fast
MAX_NODES = 50_000           # arrangements checked per solve; the best found so far is kept

MEALS = ('breakfast', 'lunch', 'dinner')
TIER = {'time': 1, 'food': 2, 'separation': 3}
SEPARATION_STEPS = (0.75, 0.5, 0.25, 0)   # bend spacing gradually before dropping it
NO_RULE = 'The label gives no timing rule for this drug — ask your pharmacist.'


# ── helpers ──

def to_min(hhmm):
    h, m = hhmm.split(':')
    return int(h) * 60 + int(m)


def to_hhmm(minutes):
    return f'{minutes // 60:02d}:{minutes % 60:02d}'


def load_rules(ingredient):
    path = os.path.join(RULES_DIR, f'{slug(ingredient)}.json')
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)['rules']


class Day:
    def __init__(self, routine):
        self.wake = to_min(routine.get('wake_time', '07:00'))
        self.bed = to_min(routine.get('bed_time', '22:30'))
        self.meals = [(name, to_min(routine[f'{name}_time'])) for name in MEALS if routine.get(f'{name}_time')]
        self.slots = list(range(self.wake, self.bed + 1, SLOT))
        anchors = {self.wake, self.bed}
        for _, m in self.meals:
            anchors |= {m, m - 30, m - 60, m + 120}
        self.anchors = anchors

    def next_meal(self, t):
        later = [(m, name) for name, m in self.meals if m >= t]
        return min(later) if later else None


# ── one drug's rules ──

class Med:
    def __init__(self, med, rules):
        self.name = med['name']
        self.ingredient = med.get('ingredient') or med['name']
        self.rules = rules or {}
        label_freq = (self.rules.get('frequency') or {}).get('times_per_day')
        self.doses = int(med.get('times_per_day') or label_freq or 1)
        self.min_gap = (self.rules.get('frequency') or {}).get('min_hours_between_doses')
        food = self.rules.get('food') or {}
        self.food = food.get('requirement') if food.get('requirement') not in (None, 'any') else None
        self.food_quote = food.get('quote')
        self.empty_before = food.get('minutes_before_food') or EMPTY_BEFORE_MIN
        self.empty_after = (food.get('hours_after_food') or 0) * 60 or EMPTY_AFTER_MIN
        tod = self.rules.get('time_of_day') or {}
        self.time = tod.get('when') if tod.get('when') not in (None, 'any') else None
        self.time_quote = tod.get('quote')
        # "before the first food, drink, or medication of the day" -> every other pill waits
        self.first_of_day = bool(self.food == 'empty_stomach' and self.food_quote
                                 and 'medication' in self.food_quote.lower())

    def food_ok(self, t, day):
        if self.food == 'with_food':
            return any(m <= t <= m + WITH_FOOD_MIN for _, m in day.meals)
        if self.food == 'empty_stomach':
            return all(t <= m - self.empty_before or t >= m + self.empty_after for _, m in day.meals)
        if self.food == 'before_meal':
            far, near = BEFORE_MEAL_MIN
            return any(m - far <= t <= m - near for _, m in day.meals)
        return True

    def time_ok(self, t, day):
        if self.time == 'morning':
            return t < MORNING_END
        if self.time == 'evening':
            return t >= EVENING_START
        if self.time == 'bedtime':
            return t >= day.bed - BEDTIME_WINDOW
        return True

    def gap_minutes(self, day):
        if self.min_gap:
            return self.min_gap * 60
        # No label gap: spread doses across the waking day
        return int((day.bed - day.wake) / self.doses * 0.66) if self.doses > 1 else 0


# ── rules between drugs ──

def separations(meds):
    """Pairwise spacing constraints: (id, a, b, before_min, after_min, quote, label_from)."""
    out = []
    for a in meds:
        for sep in a.rules.get('separations') or []:
            before, after = sep.get('hours_before'), sep.get('hours_after')
            if before is None and after is None:
                continue
            for b in meds:
                if b is not a and mentions(sep.get('from'), b.ingredient):
                    # One id per drug pair: a label can match the same pair several ways
                    out.append({'id': f'separation:{a.name}:{b.name}', 'a': a, 'b': b,
                                'before': None if before is None else before * 60,
                                'after': None if after is None else after * 60,
                                'quote': sep.get('quote'), 'from': sep.get('from')})
        if a.first_of_day:
            for b in meds:
                if b is not a:
                    out.append({'id': f'separation:{a.name}:{b.name}:first', 'a': a, 'b': b,
                                'before': a.empty_before, 'after': None,
                                'quote': a.food_quote, 'from': 'any other medication'})
    return out


def pair_ok(sep, ta, tb):
    """a at ta, b at tb. 'before' = a at least N min before b; 'after' = a at least N min after b.
    When the label gives only one direction, the other order isn't allowed."""
    if ta <= tb:
        return sep['before'] is not None and tb - ta >= sep['before']
    return sep['after'] is not None and ta - tb >= sep['after']


def active_separations(meds, relaxed):
    """Separations after bending: relaxed maps rule id -> fraction of the label's gap still kept."""
    out = []
    for s in separations(meds):
        keep = relaxed.get(s['id'], 1)
        if keep == 0:
            continue
        if keep < 1:
            s = dict(s, label_before=s['before'], label_after=s['after'],
                     before=None if s['before'] is None else s['before'] * keep,
                     after=None if s['after'] is None else s['after'] * keep)
        out.append(s)
    return out


# ── search ──

def _candidates(med, day, relaxed, locked, earliest):
    fixed = {i: t for (name, i), t in locked.items() if name == med.name}
    free = med.doses - len(fixed)
    slots = [t for t in day.slots
             if t >= earliest
             and (f'food:{med.name}' in relaxed or med.food_ok(t, day))
             and (f'time:{med.name}' in relaxed or med.time_ok(t, day))]
    gap = med.gap_minutes(day)
    combos = []
    for combo in itertools.combinations(slots, free):
        times = sorted(list(fixed.values()) + list(combo))
        if all(b - a >= gap for a, b in zip(times, times[1:])):
            combos.append(tuple(times))
    combos.sort(key=lambda c: (sum(t not in day.anchors for t in c), c))
    return combos[:MAX_COMBOS]


def _solve(meds, day, relaxed, locked, earliest):
    seps = active_separations(meds, relaxed)
    options = {m.name: _candidates(m, day, relaxed, locked, earliest) for m in meds}
    if any(not opts for opts in options.values()):
        return None
    order = sorted(meds, key=lambda m: len(options[m.name]))
    best = {'score': None, 'plan': None}
    nodes = [0]

    def fits(plan, med, times):
        for s in seps:
            other = s['b'] if s['a'] is med else s['a'] if s['b'] is med else None
            if other is None or other.name not in plan:
                continue
            a_times = times if s['a'] is med else plan[s['a'].name]
            b_times = plan[s['b'].name] if s['a'] is med else times
            if not all(pair_ok(s, ta, tb) for ta in a_times for tb in b_times):
                return False
        return True

    def search(i, plan, distinct, penalty):
        if i == len(order):
            best['score'], best['plan'] = (len(distinct), penalty), dict(plan)
            return
        med = order[i]
        # Try arrangements that reuse pill times already in the plan first
        ranked = sorted(options[med.name], key=lambda ts: len(set(ts) - distinct))
        for times in ranked:
            nodes[0] += 1
            if nodes[0] > MAX_NODES:
                return
            new_distinct = distinct | set(times)
            new_penalty = penalty + sum(t not in day.anchors for t in times)
            if best['score'] and (len(new_distinct), new_penalty) >= best['score']:
                continue
            if fits(plan, med, times):
                plan[med.name] = times
                search(i + 1, plan, new_distinct, new_penalty)
                del plan[med.name]

    search(0, {}, frozenset(), 0)
    return best['plan']


def _relaxable(meds):
    ids = []
    for m in meds:
        if m.time:
            ids.append((TIER['time'], f'time:{m.name}'))
        if m.food:
            ids.append((TIER['food'], f'food:{m.name}'))
    ids += [(TIER['separation'], s['id']) for s in separations(meds)]
    return sorted(set(ids))


# ── explanations ──

def _food_text(med, t, day):
    nxt = day.next_meal(t)
    if med.food == 'with_food':
        return 'With food — taken with a meal'
    if med.food == 'empty_stomach':
        when = f'{(nxt[0] - t)} min before {nxt[1]}' if nxt else 'well after your last meal'
        return f'Empty stomach — {when}'
    if med.food == 'before_meal':
        return f'Before a meal — {nxt[0] - t} min before {nxt[1]}' if nxt else 'Before a meal'
    return None


def _explain(meds, plan, day, relaxed, locked):
    by_name = {m.name: m for m in meds}
    seps = active_separations(meds, relaxed)
    doses = []
    for name, times in plan.items():
        med = by_name[name]
        taken = {t for (n, _), t in locked.items() if n == name}
        for i, t in enumerate(times):
            reasons = []
            if t in taken:
                reasons.append({'text': f'Taken at {to_hhmm(t)}', 'quote': None})
            if med.food and f'food:{name}' not in relaxed:
                reasons.append({'text': _food_text(med, t, day), 'quote': med.food_quote})
            if med.time and f'time:{name}' not in relaxed:
                reasons.append({'text': f'{med.time.capitalize()} dose', 'quote': med.time_quote})
            if med.first_of_day and any(s['a'] is med and s['from'] == 'any other medication' for s in seps):
                reasons.append({'text': f'First pill of the day — other pills wait {med.empty_before} min',
                                'quote': med.food_quote})
            # One line per other drug, even when its label matched several ways
            spacing = {}
            for s in seps:
                if s['a'] is not med and s['b'] is not med:
                    continue
                other = s['b'] if s['a'] is med else s['a']
                if s['from'] == 'any other medication':
                    if s['b'] is med:
                        spacing.setdefault(other.name, (s['before'] / 60, f'after {other.name}', s['quote']))
                    continue
                hours = max(v for v in (s['before'], s['after']) if v is not None) / 60
                what = f'from {other.name}'
                if 'label_before' in s:
                    label_hours = max(v for v in (s['label_before'], s['label_after']) if v is not None) / 60
                    what += f' (label asks {label_hours:g} h — see alert)'
                if other.name not in spacing or hours > spacing[other.name][0]:
                    spacing[other.name] = (hours, what, s['quote'])
            for hours, what, quote in spacing.values():
                amount = f'{hours * 60:g} min' if hours < 1 else f'{hours:g} h'
                reasons.append({'text': f'Kept {amount} {what}', 'quote': quote})
            for rule_id, keep in relaxed.items():
                parts = rule_id.split(':')
                if keep == 0 and name in parts[1:3]:
                    what = {'food': 'Food rule', 'time': 'Time-of-day rule'}.get(parts[0])
                    if parts[0] == 'separation':
                        what = f'Spacing from {parts[2] if parts[1] == name else parts[1]}'
                    reasons.append({'text': f'⚠ {what} could not be kept — see alert', 'quote': None})
            if not reasons:
                reasons.append({'text': NO_RULE, 'quote': None})
            doses.append({'med': name, 'dose': i + 1, 'of': len(times), 'time': to_hhmm(t),
                          'minutes': t, 'reasons': reasons})
    doses.sort(key=lambda d: (d['minutes'], d['med']))
    return doses


def _bent(meds, rule_id, keep):
    kind, name = rule_id.split(':')[:2]
    med = next(m for m in meds if m.name == name)
    if kind == 'time':
        return {'med': name, 'rule': rule_id, 'quote': med.time_quote,
                'text': f"{name}'s {med.time} timing couldn't fit with your other pills, so it was moved. "
                        f"Ask your pharmacist whether this is OK."}
    if kind == 'food':
        return {'med': name, 'rule': rule_id, 'quote': med.food_quote,
                'text': f"{name}'s food rule ({med.food.replace('_', ' ')}) couldn't fit with your other pills "
                        f"and meals. Ask your pharmacist whether to change the timing."}
    sep = next(s for s in separations(meds) if s['id'] == rule_id)
    label_hours = max(v for v in (sep['before'], sep['after']) if v is not None) / 60
    if keep:
        gap = f'are kept {label_hours * keep:g} h apart, but the label asks for {label_hours:g} h'
    else:
        gap = f"couldn't be kept apart at all (the label asks for {label_hours:g} h)"
    return {'med': name, 'rule': rule_id, 'quote': sep['quote'],
            'text': f"{sep['a'].name} and {sep['b'].name} {gap}. Your day doesn't have room for every rule. "
                    f"Ask your pharmacist — they may change a dose time or prescription."}


# ── public ──

def build_schedule(routine, meds, rules_by_ingredient=None, locked=None, earliest=None):
    """routine: wake/breakfast/lunch/dinner/bed times ('HH:MM').
    meds: [{'name', 'ingredient', 'times_per_day'}].
    locked: {(med name, dose index): 'HH:MM'} for doses already taken (missed-dose re-planning).
    earliest: 'HH:MM' — doses not locked must be at or after this time.
    """
    day = Day(routine)
    rules_by_ingredient = rules_by_ingredient or {}
    med_objs = []
    for m in meds:
        ing = m.get('ingredient') or m['name']
        rules = rules_by_ingredient.get(ing) or load_rules(ing)
        med_objs.append(Med(m, rules))
    locked = {k: to_min(v) for k, v in (locked or {}).items()}
    earliest = to_min(earliest) if earliest else day.wake

    relaxed, plan = {}, _solve(med_objs, day, {}, locked, earliest)
    if plan is None:
        # Bend one rule, least important first. Spacing is bent gradually; among the options,
        # keep as much of the label's gap as possible, then the fewest pill times.
        for tier in sorted(set(t for t, _ in _relaxable(med_objs))):
            tries = []
            for _, rule_id in (r for r in _relaxable(med_objs) if r[0] == tier):
                for keep in (SEPARATION_STEPS if tier == TIER['separation'] else (0,)):
                    p = _solve(med_objs, day, {rule_id: keep}, locked, earliest)
                    if p:
                        tries.append((-keep, len({t for ts in p.values() for t in ts}), rule_id, keep, p))
                        break
            if tries:
                _, _, rule_id, keep, plan = min(tries, key=lambda x: x[:2])
                relaxed = {rule_id: keep}
                break
    if plan is None:
        return {'ok': False, 'doses': [], 'bent_rules': [],
                'error': "Morpheus couldn't fit these medications into your day, even bending one rule. "
                         "Please ask your pharmacist to review your schedule."}

    doses = _explain(med_objs, plan, day, relaxed, locked)
    return {
        'ok': True,
        'doses': doses,
        'pill_times': len({d['minutes'] for d in doses}),
        'events': [{'name': 'Wake', 'time': to_hhmm(day.wake)}]
                  + [{'name': n.capitalize(), 'time': to_hhmm(t)} for n, t in day.meals]
                  + [{'name': 'Bedtime', 'time': to_hhmm(day.bed)}],
        'bent_rules': [_bent(med_objs, r, keep) for r, keep in relaxed.items()],
        'missing_rules': [m.name for m in med_objs if not m.rules],
    }
