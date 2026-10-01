from flask import Flask, render_template, request, jsonify, session, redirect, url_for
import json
import os
import re
from datetime import date, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
from database import (init_db, create_user, get_user_by_username, get_user_by_id,
                      get_routine, save_routine, get_medications, add_medication, delete_medication,
                      log_dose, undo_dose, get_dose_logs,
                      add_side_effect, get_side_effects, delete_side_effect)
import rxnorm
import extractor
import side_effects
import lifestyle
import scheduler
from scheduler import build_schedule

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'morpheus_dev_secret_change_in_production')

init_db()
if os.environ.get('DEMO_PASSWORD'):
    from demo import seed_demo
    seed_demo(os.environ.get('DEMO_USERNAME', 'maria'), os.environ['DEMO_PASSWORD'])


def get_current_user():
    user_id = session.get('user_id')
    if not user_id:
        return None
    return get_user_by_id(user_id)


def require_login():
    if not session.get('user_id'):
        return jsonify({'error': 'Not logged in', 'redirect': '/login'}), 401
    return None


# ── AUTH ROUTES ──

@app.route('/')
def index():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return redirect(url_for('dashboard'))


@app.route('/login')
def login():
    if session.get('user_id'):
        return redirect(url_for('dashboard'))
    return render_template('login.html')


@app.route('/dashboard')
def dashboard():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    # New users enter their meal and bed times first
    if not get_routine(session['user_id']):
        return redirect(url_for('settings'))
    return render_template('dashboard.html')


@app.route('/settings')
def settings():
    if not session.get('user_id'):
        return redirect(url_for('login'))
    return render_template('settings.html', first_time=not get_routine(session['user_id']))


@app.route('/api/signup', methods=['POST'])
def signup():
    data = request.json
    username = data.get('username', '').strip()
    password = data.get('password', '').strip()
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    if len(username) < 3:
        return jsonify({'error': 'Username must be at least 3 characters'}), 400
    if len(password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    password_hash = generate_password_hash(password)
    user = create_user(username, password_hash)
    if not user:
        return jsonify({'error': 'Username already taken'}), 400
    session['user_id'] = user['id']
    session['username'] = user['username']
    return jsonify({'success': True, 'username': user['username']})


@app.route('/api/login', methods=['POST'])
def api_login():
    data = request.json
    username = data.get('username', '').strip()
    password = data.get('password', '').strip()
    user = get_user_by_username(username)
    if not user or not check_password_hash(user['password_hash'], password):
        return jsonify({'error': 'Invalid username or password'}), 401
    session['user_id'] = user['id']
    session['username'] = user['username']
    return jsonify({'success': True, 'username': user['username']})


@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'success': True})


@app.route('/api/me')
def me():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    return jsonify({'username': user['username'], 'user_id': user['id']})


@app.route('/api/dashboard')
def api_dashboard():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    return jsonify({
        'username': user['username'],
        'routine': get_routine(user['id']),
        'medications': get_medications(user['id']),
    })


# ── SETUP ROUTES ──

ROUTINE_FIELDS = ['wake_time', 'breakfast_time', 'lunch_time', 'dinner_time', 'bed_time']
DEFAULT_ROUTINE = {'wake_time': '07:00', 'breakfast_time': '08:00', 'lunch_time': '12:30',
                   'dinner_time': '18:30', 'bed_time': '22:30'}


def rule_summary(rules):
    """Short plain-language tags for what a label says, for the medication list."""
    if not rules:
        return []
    tags = []
    food = (rules.get('food') or {}).get('requirement')
    tags += {'with_food': ['with food'], 'empty_stomach': ['empty stomach'],
             'before_meal': ['before a meal']}.get(food, [])
    when = (rules.get('time_of_day') or {}).get('when')
    if when and when != 'any':
        tags.append(when)
    seps = [s for s in rules.get('separations') or [] if s.get('hours_before') or s.get('hours_after')]
    if seps:
        tags.append(f"keep apart from {len(seps)} {'thing' if len(seps) == 1 else 'things'}")
    return tags or ['no timing rule on label']


def pretty_name(name):
    """'calcium carbonate' -> 'Calcium carbonate', 'metFORMIN' -> 'Metformin', 'Synthroid' stays."""
    name = ' '.join(name.split())
    # RxNorm writes some names in "tall man" letters (metFORMIN) to prevent mix-ups
    if name == name.lower() or re.search(r'[a-z][A-Z]{2,}', name):
        return name.lower().capitalize()
    return name


def med_with_rules(med):
    rules = extractor.load_cached_rules(med['ingredient'] or med['display_name'])
    ingredient = med['ingredient'] or ''
    # Brand names get the generic name as a second line
    generic = ingredient if ingredient and ingredient != med['display_name'].lower() else None
    missed = (rules or {}).get('missed_dose') or {}
    return dict(med, generic=generic, rules_ready=rules is not None, rule_tags=rule_summary(rules),
                missed_policy=missed.get('policy'), missed_quote=missed.get('quote'))


def parse_date(value):
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


@app.route('/api/routine', methods=['GET', 'POST'])
def api_routine():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if request.method == 'GET':
        return jsonify(get_routine(user['id']) or DEFAULT_ROUTINE)
    data = request.json or {}
    values = [str(data.get(f, '')).strip() for f in ROUTINE_FIELDS]
    if not all(re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', v) for v in values):
        return jsonify({'error': 'Please fill in every time.'}), 400
    if values != sorted(values):
        return jsonify({'error': 'Times should go in order: wake, breakfast, lunch, dinner, bed.'}), 400
    save_routine(user['id'], *values)
    return jsonify({'success': True})


@app.route('/api/drugs/suggest')
def api_drug_suggest():
    if not session.get('user_id'):
        return jsonify({'error': 'Not logged in'}), 401
    try:
        return jsonify({'names': [pretty_name(n) for n in rxnorm.suggest(request.args.get('q', ''))]})
    except Exception:
        return jsonify({'names': []})


@app.route('/api/medications', methods=['GET', 'POST'])
def api_medications():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if request.method == 'GET':
        return jsonify({'medications': [med_with_rules(m) for m in get_medications(user['id'])]})

    data = request.json or {}
    name = data.get('name', '').strip()
    dose = data.get('dose', '').strip()
    start_date = parse_date(data.get('start_date')) or date.today()
    end_date = parse_date(data.get('end_date'))
    weekday = None
    if data.get('frequency') == 'weekly':
        times_per_day = 1
        try:
            weekday = int(data.get('weekday'))
        except (TypeError, ValueError):
            weekday = -1
        if not 0 <= weekday <= 6:
            return jsonify({'error': 'Pick which day of the week.'}), 400
    else:
        try:
            times_per_day = int(data.get('times_per_day', 1))
        except (TypeError, ValueError):
            times_per_day = 0
    if not name:
        return jsonify({'error': 'Type a medication name.'}), 400
    if not 1 <= times_per_day <= 6:
        return jsonify({'error': 'Times per day should be between 1 and 6.'}), 400
    if data.get('end_date') and not end_date:
        return jsonify({'error': "That end date doesn't look right."}), 400
    if end_date and end_date < start_date:
        return jsonify({'error': 'The end date is before today.'}), 400

    try:
        norm = rxnorm.normalize(name)
    except Exception:
        norm = None
    if not norm:
        return jsonify({'error': f'Could not find "{name}". Check the spelling or try the generic name.'}), 400
    ingredient = norm['ingredient']
    if any((m['ingredient'] or '') == ingredient for m in get_medications(user['id'])):
        return jsonify({'error': f'{ingredient.capitalize()} is already on your list.'}), 400

    # Read the label now (first time only), so the schedule is ready right away
    warning = None
    try:
        extractor.get_rules(ingredient)
        try:
            lifestyle.get_lifestyle(ingredient)
        except Exception:
            pass  # timing rules still work; Today's rules just won't cover alcohol, sun, etc. for this drug
    except Exception:
        warning = ("Morpheus couldn't read this drug's label, so it has no timing rules yet. "
                   "Ask your pharmacist when to take it.")
    display = pretty_name(name)
    med = add_medication(user['id'], display, norm['rxcui'], ingredient, dose, times_per_day,
                         start_date.isoformat(), end_date.isoformat() if end_date else None, weekday)
    return jsonify({'medication': med_with_rules(med), 'warning': warning})


@app.route('/api/medications/<int:med_id>', methods=['DELETE'])
def api_delete_medication(med_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if not delete_medication(med_id, user['id']):
        return jsonify({'error': 'Medication not found'}), 404
    return jsonify({'success': True})


# ── SCHEDULE ──

WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def taking_on(med, day):
    """Is this medication taken on this date? (course dates and once-a-week day)"""
    start = parse_date(med.get('start_date'))
    end = parse_date(med.get('end_date'))
    if start and day < start:
        return False
    if end and day > end:
        return False
    return med.get('weekday') is None or med['weekday'] == day.weekday()


EMPTY_PLAN = {'ok': True, 'doses': [], 'bent_rules': [], 'pill_times': 0}
DOSE_STATUSES = ('taken', 'late', 'skipped')


def schedule_input(meds):
    return [{'name': m['display_name'], 'ingredient': m['ingredient'], 'times_per_day': m['times_per_day']}
            for m in meds]


def apply_dose_logs(routine, meds, plan, logs):
    """Mark logged doses on today's plan. A late dose re-plans the rest of the day around
    the time it was actually taken. Returns (plan, replanned summary or None)."""
    if not plan['ok']:
        return plan, None
    names ={m['id']: m['display_name'] for m in meds}
    log_for = {(names[l['med_id']], l['dose_index']): l for l in logs if l['med_id'] in names}
    base_time = {(d['med'], d['dose'] - 1): d['time'] for d in plan['doses']}

    replanned = None
    late = [l for l in log_for.values() if l['status'] == 'late' and l['taken_time']]
    if late:
        # Doses already dealt with stay put (a late one at the time it was really taken);
        # every other dose is re-planned for after the latest late dose
        locked = {k: l['taken_time'] if l['status'] == 'late' else base_time[k]
                  for k, l in log_for.items() if k in base_time}
        trigger = max(late, key=lambda l: l['taken_time'])
        new_plan = build_schedule(routine, schedule_input(meds), locked=locked, earliest=trigger['taken_time'])
        if new_plan['ok']:
            moved = [{'med': d['med'], 'from': base_time[k], 'to': d['time']}
                     for d in new_plan['doses']
                     for k in [(d['med'], d['dose'] - 1)]
                     if k in base_time and k not in log_for and base_time[k] != d['time']]
            replanned = {'med': names[trigger['med_id']], 'taken_time': trigger['taken_time'], 'moved': moved}
            plan = new_plan

    doses = []
    for d in plan['doses']:
        entry = log_for.get((d['med'], d['dose'] - 1))
        if entry and entry['status'] == 'skipped':
            # Held in place only so the re-plan works around it; it wasn't taken
            d = dict(d, reasons=[r for r in d['reasons'] if not r['text'].startswith('Taken at')])
        doses.append(dict(d, log={'status': entry['status'], 'taken_time': entry['taken_time']} if entry else None))
    return dict(plan, doses=doses), replanned


@app.route('/api/doses', methods=['POST', 'DELETE'])
def api_doses():
    """Record (POST) or undo (DELETE) what happened to one planned dose."""
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    data = request.json or {}
    day = parse_date(data.get('date'))
    try:
        med_id, dose_index = int(data.get('med_id')), int(data.get('dose')) - 1
    except (TypeError, ValueError):
        return jsonify({'error': 'Which dose?'}), 400
    if not day or dose_index < 0 or med_id not in {m['id'] for m in get_medications(user['id'])}:
        return jsonify({'error': 'Dose not found'}), 404
    if request.method == 'DELETE':
        undo_dose(user['id'], med_id, day.isoformat(), dose_index)
        return jsonify({'success': True})
    status = data.get('status')
    taken_time = (data.get('taken_time') or '').strip() or None
    if status not in DOSE_STATUSES:
        return jsonify({'error': 'Unknown status'}), 400
    if status in ('taken', 'late') and not (taken_time and re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', taken_time)):
        return jsonify({'error': 'What time did you take it?'}), 400
    log_dose(user['id'], med_id, day.isoformat(), dose_index, status, taken_time if status != 'skipped' else None)
    return jsonify({'success': True})


@app.route('/api/schedule')
def api_schedule():
    """The plan for `days` days from `start` (the patient's local date)."""
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    routine = get_routine(user['id'])
    if not routine:
        return jsonify({'error': 'Set your routine first', 'redirect': '/settings'}), 400
    start = parse_date(request.args.get('start')) or date.today()
    try:
        days = min(max(int(request.args.get('days', 1)), 1), 14)
    except ValueError:
        days = 1
    meds = get_medications(user['id'])

    plans = {}  # the same set of medications gives the same plan
    out = []
    for i in range(days):
        day = start + timedelta(days=i)
        todays = [m for m in meds if taking_on(m, day)]
        key = tuple(m['id'] for m in todays)
        if key not in plans:
            plans[key] = build_schedule(routine, schedule_input(todays)) if todays else EMPTY_PLAN
        plan = plans[key]
        replanned = None
        if i == 0 and todays:
            # Today follows what actually happened: taken, late and skipped doses
            plan, replanned = apply_dose_logs(routine, todays, plan, get_dose_logs(user['id'], day.isoformat()))
        ids = {m['display_name']: m['id'] for m in todays}
        out.append({
            'date': day.isoformat(),
            'weekday': WEEKDAYS[day.weekday()],
            'ok': plan['ok'],
            'error': plan.get('error'),
            'doses': [dict(d, med_id=d.get('med_id') or ids.get(d['med'])) for d in plan['doses']],
            'bent_rules': plan['bent_rules'],
            'pill_times': plan.get('pill_times', 0),
            'replanned': replanned,
        })
    return jsonify({
        'days': out,
        'events': [{'name': 'Wake', 'time': routine['wake_time']},
                   {'name': 'Breakfast', 'time': routine['breakfast_time']},
                   {'name': 'Lunch', 'time': routine['lunch_time']},
                   {'name': 'Dinner', 'time': routine['dinner_time']},
                   {'name': 'Bedtime', 'time': routine['bed_time']}],
    })


# ── TODAY'S RULES ──

WHEN_WORDS = {'morning': 'in the morning', 'evening': 'in the evening', 'bedtime': 'at bedtime'}
VERDICT_KIND = {'avoid': 'dont', 'limit': 'careful', 'caution': 'careful', 'ok': 'do'}
KIND_ORDER = {'dont': 0, 'careful': 1, 'do': 2, 'unknown': 3}


DUPLICATE_TIMING = re.compile(r'meal|food|empty stomach|morning|evening|bedtime', re.I)
LIFESTYLE_WORDS = re.compile('|'.join(p for _, p in lifestyle.TOPICS.values()), re.I)


def unverified_paths(name):
    """Rule paths whose quotes failed the label check at extraction time."""
    try:
        with open(extractor.rules_path(name)) as f:
            return {u['rule'] for u in json.load(f).get('unverified_quotes', [])}
    except (OSError, ValueError):
        return set()


def source(med, quote, why=None):
    return {'med': med, 'why': why, 'quote': quote}


def todays_rules(meds):
    """Plain do / don't / be-careful bullets for today's medications, each with its label sources."""
    objs = [scheduler.Med({'name': m['display_name'], 'ingredient': m['ingredient'], 'times_per_day': m['times_per_day']},
                          scheduler.load_rules(m['ingredient'] or m['display_name'])) for m in meds]
    unverified = {m['display_name']: unverified_paths(m['ingredient'] or m['display_name']) for m in meds}
    items, extras, has_rule = [], [], set()

    # When to take each pill (the same rules the scheduler follows)
    for med in objs:
        parts, sources = [], []
        if med.first_of_day:
            parts.append(f'first thing, at least {med.empty_before} min before any food, drink or other pill')
            sources.append(source(med.name, med.food_quote))
        elif med.food == 'empty_stomach':
            parts.append(f'on an empty stomach, at least {med.empty_before} min before food')
            sources.append(source(med.name, med.food_quote))
        elif med.food == 'with_food':
            parts.append('with a meal')
            sources.append(source(med.name, med.food_quote))
        elif med.food == 'before_meal':
            parts.append('before a meal')
            sources.append(source(med.name, med.food_quote))
        if med.time:
            parts.insert(0, WHEN_WORDS.get(med.time, med.time))
            if med.time_quote and med.time_quote != med.food_quote:
                sources.append(source(med.name, med.time_quote))
        if parts:
            items.append({'kind': 'do', 'text': f'Take {med.name} ' + ', '.join(parts), 'sources': sources})
            has_rule.add(med.name)
        for i, other in enumerate(med.rules.get('other_instructions') or []):
            text = other.get('instruction') or ''
            if not text or not other.get('quote') or f'other_instructions[{i}]' in unverified[med.name]:
                continue  # never show an instruction whose quote isn't really on the label
            if (med.food or med.time) and DUPLICATE_TIMING.search(text) or LIFESTYLE_WORDS.search(text):
                continue  # already a bullet above, or covered under everyday activities below
            extras.append({'kind': 'do', 'text': f"{med.name}: {text.rstrip('.')}",
                           'sources': [source(med.name, other['quote'])]})
            has_rule.add(med.name)

    # Spacing between pills, one bullet per pair
    pairs = {}
    for s in scheduler.separations(objs):
        if s['from'] == 'any other medication':
            continue
        key = tuple(sorted((s['a'].name, s['b'].name)))
        pairs.setdefault(key, []).append(s)
    for (x, y), seps in pairs.items():
        s = max(seps, key=lambda s: max(v or 0 for v in (s['before'], s['after'])))
        before, after = s['before'], s['after']
        if before and after and before != after:
            text = f"Take {s['a'].name} at least {before / 60:g} h before or {after / 60:g} h after {s['b'].name}"
        else:
            text = f"Keep {x} and {y} at least {(before or after) / 60:g} hours apart"
        items.append({'kind': 'do', 'text': text, 'sources': [source(s['a'].name, s['quote'])]})
        has_rule.update((x, y))

    items += extras

    # Everyday activities, from what each label says
    not_mentioned = []
    for topic, (title, _) in lifestyle.TOPICS.items():
        said = []
        for m in meds:
            advice = (lifestyle.load_cached(m['ingredient'] or m['display_name']) or {}).get(topic)
            if advice:
                said.append((m['display_name'], advice))
        if not said:
            not_mentioned.append(title.lower())
            continue
        strongest = min(said, key=lambda x: ['avoid', 'limit', 'caution', 'ok'].index(x[1]['verdict']))
        names = ', '.join(name for name, _ in said)
        items.append({'kind': VERDICT_KIND[strongest[1]['verdict']], 'topic': title,
                      'text': f"{strongest[1]['advice'].rstrip('.')} ({names})",
                      'sources': [source(name, a['quote'], a.get('why')) for name, a in said]})

    for med in objs:
        if med.name not in has_rule:
            items.append({'kind': 'unknown', 'text': f'{med.name}: the label gives no timing rule. Ask your pharmacist.',
                          'sources': []})
    if not_mentioned:
        items.append({'kind': 'unknown', 'sources': [],
                      'text': 'Your labels don\'t mention ' + ', '.join(not_mentioned[:-1]) +
                              (' or ' if len(not_mentioned) > 1 else '') + not_mentioned[-1] +
                              '. Ask your pharmacist if they matter for you.'})
    items.sort(key=lambda i: KIND_ORDER[i['kind']])
    return items


@app.route('/api/today-rules')
def api_today_rules():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    day = parse_date(request.args.get('date')) or date.today()
    meds = [m for m in get_medications(user['id']) if taking_on(m, day)]
    return jsonify({'items': todays_rules(meds) if meds else []})


# ── SIDE-EFFECT LOG ──

SEVERITIES = ('mild', 'moderate', 'severe')


def side_effect_entry(row):
    return dict(row, result=json.loads(row.pop('result_json')))


@app.route('/api/side-effects/symptoms')
def api_symptom_names():
    if not session.get('user_id'):
        return jsonify({'error': 'Not logged in'}), 401
    return jsonify({'symptoms': list(side_effects.SYMPTOMS)})


@app.route('/api/side-effects', methods=['GET', 'POST'])
def api_side_effects():
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if request.method == 'GET':
        return jsonify({'entries': [side_effect_entry(r) for r in get_side_effects(user['id'])],
                        'medwatch_url': side_effects.MEDWATCH_URL})
    data = request.json or {}
    symptom = ' '.join(str(data.get('symptom', '')).split())[:80]
    severity = data.get('severity') if data.get('severity') in SEVERITIES else None
    occurred_at = str(data.get('occurred_at', '')).strip()
    note = str(data.get('note', '')).strip()[:500] or None
    if not symptom:
        return jsonify({'error': 'What did you notice?'}), 400
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}', occurred_at):
        return jsonify({'error': 'When did it happen?'}), 400
    day = parse_date(occurred_at[:10])
    meds = [m for m in get_medications(user['id']) if day and taking_on(m, day)] or get_medications(user['id'])
    if not meds:
        return jsonify({'error': 'Add your medications first, so Morpheus can check their labels.'}), 400
    result = side_effects.check_symptom(symptom, [
        {'id': m['id'], 'display_name': m['display_name'], 'ingredient': m['ingredient'] or m['display_name']}
        for m in meds])
    row = add_side_effect(user['id'], symptom, severity, occurred_at, note, json.dumps(result))
    return jsonify({'entry': side_effect_entry(row)})


@app.route('/api/side-effects/<int:entry_id>', methods=['DELETE'])
def api_delete_side_effect(entry_id):
    user = get_current_user()
    if not user:
        return jsonify({'error': 'Not logged in'}), 401
    if not delete_side_effect(entry_id, user['id']):
        return jsonify({'error': 'Entry not found'}), 404
    return jsonify({'success': True})


@app.route('/summary')
def summary():
    """A printable page for the patient to bring to their doctor or pharmacist."""
    user = get_current_user()
    if not user:
        return redirect(url_for('login'))
    meds = [med_with_rules(m) for m in get_medications(user['id'])]
    for m in meds:
        m['how_often'] = (f"once a week, every {WEEKDAYS[m['weekday']]}" if m['weekday'] is not None
                          else 'once a day' if m['times_per_day'] == 1 else f"{m['times_per_day']} times a day")
    return render_template('summary.html', username=user['username'], meds=meds,
                           routine=get_routine(user['id']),
                           entries=[side_effect_entry(r) for r in get_side_effects(user['id'])],
                           medwatch_url=side_effects.MEDWATCH_URL)


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
